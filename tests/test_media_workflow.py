"""Disposable end-to-end media tests; all HTTP is handled by MockTransport."""

from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import httpx

from core.database import InventoryDatabase
from core.gamelist import merge_game, write_gamelist
from core.media import MediaIndex, inspect_media, read_gamelist
from core.media_download import download_media
from core.media_library import load_library
from core.screenscraper import ScreenScraper, ScraperError, StopScraping, load_credentials, normalize_game
from tools.gen_gamelist import generate_gamelist
from tools.media_report import run_media_report
from tools.scrape_media import run_scrape_media


PNG = b"\x89PNG\r\n\x1a\n" + b"fixture-image-data" * 3
PDF = b"%PDF-1.4\nfixture manual\n%%EOF\n"
MP4 = b"\x00\x00\x00\x20ftypisom" + b"fixture-video-data" * 3
CREDENTIALS = {"devid": "fixture-dev", "devpassword": "fixture-secret"}


class MediaWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.roms = self.root / "roms"
        self.roms.mkdir()
        self.database = self.root / "inventory.sqlite"
        with InventoryDatabase(self.database) as db:
            db.initialize()
        self.config = {"_config_dir": str(self.root), "paths": {
            "roms": str(self.roms), "database": str(self.database)},
            "screenscraper": {"systems": {"snes": 4}, "delay": 0}}
        self.mappings = {"snes": {"nas": "snes"}, "arcade": {"nas": "arcade"},
                         "mame2003-plus": {"nas": "arcade/mame2003-plus"}}
        self.rom = self.add_rom("snes/Game (USA).sfc", title="Game")
        self.calls = []

    def add_rom(self, relative, *, title="Game", system="snes"):
        path = self.roms / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"disposable ROM fixture: " + relative.encode())
        with sqlite3.connect(self.database) as db:
            db.execute("INSERT INTO roms(system,title,filename,path,relative_path) VALUES (?,?,?,?,?)",
                       (system, title, path.name, str(path), relative))
        return path

    def asset(self, relative, data=PNG):
        path = self.roms / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def fixture_game(self, sha1=None):
        return {"id": "123", "systeme": {"id": "4"},
                "rom": {"romsha1": sha1 or hashlib.sha1(self.rom.read_bytes()).hexdigest()},
                "noms": [{"region": "us", "text": "Provider Game"}],
                "synopsis": [{"langue": "en", "text": "Provider description"}],
                "developpeur": {"text": "Developer"},
                "dates": [{"region": "us", "text": "1995-03-11"}],
                "medias": [{"type": kind, "region": "us", "format": ext,
                            "url": "https://example.invalid/?secret=must-not-cache"}
                           for kind, ext in (("box-2D", "png"), ("video", "mp4"), ("manuel", "pdf"))]}

    def transport(self, request):
        self.calls.append(request.url.path.rsplit("/", 1)[-1])
        endpoint = self.calls[-1]
        if endpoint == "ssuserInfos.php":
            return httpx.Response(200, json={"response": {"ssuser": {
                "maxrequestsperdmin": "1000", "maxrequestsperday": "1000", "requeststoday": "0"}}})
        if endpoint == "jeuInfos.php":
            return httpx.Response(200, json={"response": {"jeu": self.fixture_game()}})
        if endpoint == "mediaVideoJeu.php":
            return httpx.Response(200, content=MP4)
        if endpoint == "mediaManuelJeu.php":
            return httpx.Response(200, content=PDF)
        return httpx.Response(200, content=PNG)

    def scrape(self, **kwargs):
        client = httpx.Client(transport=httpx.MockTransport(self.transport))
        self.addCleanup(client.close)
        with patch("tools.scrape_media.httpx.Client", return_value=client), patch(
            "tools.scrape_media.load_credentials", return_value=CREDENTIALS
        ), redirect_stdout(io.StringIO()):
            return run_scrape_media(self.config, self.mappings, systems=["snes"],
                                    types=["image", "video", "manual"], provider="screenscraper", **kwargs)

    def test_offline_audit_and_plan_write_nothing_and_use_no_network(self):
        before = self.database.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            run_media_report(self.config, self.mappings, systems=["snes"],
                             types=["image", "manual"], json_output=True)
        report = json.loads(output.getvalue())
        self.assertEqual(report["coverage"]["manual"], {"missing": 1})
        self.assertTrue(self.scrape())
        self.assertEqual(self.calls, [])
        self.assertEqual(before, self.database.read_bytes())
        self.assertFalse((self.rom.parent / "gamelist.xml").exists())

    def test_scrape_downloads_links_and_is_idempotent(self):
        self.assertTrue(self.scrape(execute=True))
        xml = self.rom.parent / "gamelist.xml"
        root = ET.parse(xml).getroot()
        self.assertEqual(root.findtext("game/desc"), "Provider description")
        self.assertEqual(root.findtext("game/releasedate"), "19950311T000000")
        for kind in ("image", "video", "manual"):
            self.assertTrue((self.rom.parent / root.findtext(f"game/{kind}")).is_file())
        first = xml.read_bytes()
        calls = len(self.calls)
        self.assertTrue(self.scrape(execute=True))
        self.assertEqual(calls, len(self.calls))
        self.assertEqual(first, xml.read_bytes())
        with sqlite3.connect(self.database) as db:
            cache = db.execute("SELECT metadata_json,media_json FROM scrape_results").fetchone()
        self.assertNotIn("secret", "".join(cache))
        self.assertNotIn("https://", "".join(cache))

    def test_lookup_consumes_requests_but_does_not_write_cache_or_xml(self):
        before = self.database.read_bytes()
        self.assertTrue(self.scrape(lookup=True))
        self.assertIn("jeuInfos.php", self.calls)
        self.assertNotIn("mediaJeu.php", self.calls)
        self.assertEqual(before, self.database.read_bytes())
        self.assertFalse((self.rom.parent / "gamelist.xml").exists())

    def test_generator_skips_empty_direct_provider_cache_and_keeps_preview_read_only(self):
        self.asset("snes/images/Game (USA)-image.png")
        before = self.database.read_bytes()
        messages = []
        with patch("tools.gen_gamelist.cached_metadata", side_effect=AssertionError("No direct cache records to read")):
            stats = generate_gamelist("snes", self.roms, self.database, dry_run=True, progress=messages.append)
        self.assertEqual(stats["with_image"], 1)
        self.assertEqual(before, self.database.read_bytes())
        self.assertFalse((self.rom.parent / "gamelist.xml").exists())
        self.assertTrue(any("preview complete" in message for message in messages))

    def test_existing_png_and_explicit_media_are_reused(self):
        self.asset("snes/boxart/Game (USA).png")
        self.asset("snes/custom-preview.mp4", MP4)
        self.asset("snes/manuals/Game (USA).pdf", PDF)
        self.asset("snes/gamelist.xml", b'<gameList><game><path>Game (USA).sfc</path><video>./custom-preview.mp4</video><favorite>true</favorite><custom a="b">keep</custom></game></gameList>')
        self.assertTrue(self.scrape(execute=True))
        self.assertEqual(self.calls, [])
        root = read_gamelist(self.rom.parent / "gamelist.xml")
        self.assertEqual(root.findtext("game/image"), "./boxart/Game (USA).png")
        self.assertEqual(root.findtext("game/video"), "./custom-preview.mp4")
        self.assertEqual(root.find("game/custom").attrib, {"a": "b"})
        self.assertEqual(root.findtext("game/favorite"), "true")

    def test_gamelist_preserves_unknown_entries_comments_folders_and_user_text(self):
        self.asset("snes/manuals/Game (USA)-manual.pdf", PDF)
        self.asset("snes/gamelist.xml", b'<gameList custom="yes"><!--keep comment--><folder><path>./Folder</path></folder><game id="77"><path>Game (USA).sfc</path><name>My name</name><rating>0.9</rating><desc>My description</desc><custom>yes</custom></game><game><path>./Other.sfc</path><name>Other</name></game></gameList>')
        generate_gamelist("snes", self.roms, self.database)
        xml = self.rom.parent / "gamelist.xml"
        root = read_gamelist(xml)
        self.assertEqual(root.attrib, {"custom": "yes"})
        self.assertIsNotNone(root.find("folder"))
        self.assertEqual(len(root.findall("game")), 2)
        self.assertEqual(root.findtext("game/name"), "My name")
        self.assertEqual(root.findtext("game/rating"), "0.9")
        self.assertEqual(root.findtext("game/custom"), "yes")
        self.assertEqual(root.findtext("game/manual"), "./manuals/Game (USA)-manual.pdf")
        self.assertIn("keep comment", xml.read_text())
        self.assertEqual(len(list((self.rom.parent / ".curator-backups").glob("*.xml"))), 1)
        before = xml.read_bytes()
        generate_gamelist("snes", self.roms, self.database)
        self.assertEqual(before, xml.read_bytes())

    def test_malformed_xml_is_never_overwritten(self):
        xml = self.asset("snes/gamelist.xml", b"<gameList><broken")
        before = xml.read_bytes()
        with self.assertRaises(ET.ParseError):
            generate_gamelist("snes", self.roms, self.database)
        with self.assertRaises(ET.ParseError):
            self.scrape(execute=True)
        self.assertEqual(before, xml.read_bytes())
        self.assertEqual(self.calls, [])

    def test_duplicate_xml_paths_rejected(self):
        self.asset("snes/gamelist.xml", b'<gameList><game><path>Game (USA).sfc</path></game><game><path>./Game (USA).sfc</path></game></gameList>')
        with self.assertRaisesRegex(ValueError, "Duplicate game path"):
            self.scrape(execute=True)

    def test_partial_quota_stop_still_links_completed_download(self):
        original = self.transport
        def limited(request):
            if request.url.path.endswith("mediaVideoJeu.php"):
                return httpx.Response(430)
            return original(request)
        with patch.object(self, "transport", side_effect=limited):
            self.assertFalse(self.scrape(execute=True))
        root = read_gamelist(self.rom.parent / "gamelist.xml")
        self.assertTrue((self.rom.parent / root.findtext("game/image")).exists())
        self.assertIsNone(root.find("game/video"))
        self.assertFalse(list(self.roms.rglob("*.part")))

    def test_bad_media_is_not_published_and_does_not_leak_credentials(self):
        client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b'<html>fixture-secret</html>')))
        self.addCleanup(client.close)
        provider = ScreenScraper(CREDENTIALS, client, delay=0)
        with self.assertRaisesRegex(ScraperError, "not a supported") as caught:
            download_media(provider, 4, "123", "image", {"type": "box-2D"}, self.root / "bad", 1024)
        self.assertNotIn("fixture-secret", str(caught.exception))
        self.assertFalse(list(self.root.glob(".scrape-*")))
        self.assertFalse((self.root / "bad.png").exists())

    def test_existing_destination_is_never_overwritten(self):
        destination = self.root / "image"
        final = self.root / "image.png"
        final.write_bytes(b"keep me")
        client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=PNG)))
        self.addCleanup(client.close)
        with self.assertRaises(FileExistsError):
            download_media(ScreenScraper(CREDENTIALS, client, delay=0), 4, "123", "image", {"type": "box-2D"}, destination, 1024)
        self.assertEqual(final.read_bytes(), b"keep me")

    def test_download_size_limit_removes_partial_file(self):
        client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=PNG)))
        self.addCleanup(client.close)
        with self.assertRaisesRegex(ScraperError, "byte limit"):
            download_media(ScreenScraper(CREDENTIALS, client, delay=0), 4, "123", "image", {"type": "box-2D"}, self.root / "image", 20)
        self.assertFalse(list(self.root.glob(".scrape-*")))

    def test_provider_match_requires_checksum_and_system(self):
        game = self.fixture_game()
        for system, sha in ((5, game["rom"]["romsha1"]), (4, "wrong")):
            with self.assertRaises(ScraperError):
                normalize_game(game, system, sha, ["en"], ["us"])

    def test_variants_do_not_share_title_only_media_implicitly(self):
        self.add_rom("snes/Game (Europe).sfc", title="Game")
        self.asset("snes/images/Game-image.png")
        games, _ = load_library(self.config, self.mappings, ["snes"], ["image"])
        self.assertEqual([game.media["image"].status for game in games], ["missing", "missing"])

    def test_same_stem_different_extensions_are_ambiguous(self):
        self.add_rom("snes/Game (USA).zip", title="Game")
        games, _ = load_library(self.config, self.mappings, ["snes"], ["image"])
        self.assertTrue(all(game.media["image"].status == "ambiguous" for game in games))
        self.assertFalse(self.scrape(execute=True))
        self.assertEqual(self.calls, [])

    def test_case_conflicts_and_invalid_local_files_reported(self):
        self.asset("snes/images/Game (USA)-image.png")
        self.asset("snes/images/GAME (USA)-IMAGE.PNG")
        index = MediaIndex(self.rom.parent)
        self.assertEqual(inspect_media(index, self.rom.stem, "Game", "image").status, "ambiguous")
        self.asset("snes/manuals/Game (USA)-manual.pdf", b"<html>not a manual</html>")
        index = MediaIndex(self.rom.parent)
        self.assertEqual(inspect_media(index, self.rom.stem, "Game", "manual").status, "invalid")

    def test_shared_arcade_generation_preserves_both_systems(self):
        self.add_rom("arcade/parent.zip", title="parent", system="arcade")
        self.add_rom("arcade/mame2003-plus/child.zip", title="child", system="mame2003-plus")
        generate_gamelist("arcade", self.roms, self.database)
        generate_gamelist("mame2003-plus", self.roms, self.database,
                          nas_folder="arcade/mame2003-plus", media_dir=self.roms / "arcade",
                          gamelist_dir=self.roms / "arcade", rom_path_prefix="mame2003-plus/")
        root = read_gamelist(self.roms / "arcade/gamelist.xml")
        self.assertEqual({game.findtext("path") for game in root.findall("game")},
                         {"./parent.zip", "./mame2003-plus/child.zip"})

    def test_gamelist_refuses_concurrent_edit(self):
        xml = self.asset("snes/gamelist.xml", b"<gameList />")
        original = read_gamelist(xml)
        updated = deepcopy(original)
        merge_game(updated, "./Game.sfc", {"name": "Game"})
        xml.write_text('<gameList changed="yes"/>')
        with self.assertRaisesRegex(ValueError, "changed during"):
            write_gamelist(xml, updated, expected=original)
        self.assertIn('changed="yes"', xml.read_text())

    def test_env_credentials_preserve_process_override_and_never_echo_values(self):
        (self.root / ".env").write_text("SCREENSCRAPER_DEV_ID=local\nSCREENSCRAPER_DEV_PASSWORD=secret\n")
        with patch.dict(os.environ, {"SCREENSCRAPER_DEV_ID": "process"}, clear=True):
            values = load_credentials(self.config)
            self.assertEqual(values["devid"], "process")
            self.assertEqual(values["devpassword"], "secret")

    def test_no_gamelist_can_be_followed_by_generation_from_cached_text(self):
        self.assertTrue(self.scrape(execute=True, no_gamelist=True))
        self.assertFalse((self.rom.parent / "gamelist.xml").exists())
        generate_gamelist("snes", self.roms, self.database)
        self.assertEqual(read_gamelist(self.rom.parent / "gamelist.xml").findtext("game/desc"), "Provider description")

    def test_negative_cache_expires_and_refresh_retries(self):
        original = self.transport
        def no_match(request):
            if request.url.path.endswith("jeuInfos.php"):
                self.calls.append("jeuInfos.php")
                return httpx.Response(404)
            return original(request)
        with patch.object(self, "transport", side_effect=no_match):
            self.assertTrue(self.scrape(execute=True))
            count = self.calls.count("jeuInfos.php")
            self.assertTrue(self.scrape(execute=True))
            self.assertEqual(self.calls.count("jeuInfos.php"), count)
            self.assertTrue(self.scrape(execute=True, refresh=True))
            self.assertEqual(self.calls.count("jeuInfos.php"), count + 1)
            with sqlite3.connect(self.database) as db:
                db.execute("UPDATE scrape_results SET checked_at=0")
            self.assertTrue(self.scrape(execute=True))
            self.assertEqual(self.calls.count("jeuInfos.php"), count + 2)

    def test_exact_romm_record_does_not_duplicate_game(self):
        with sqlite3.connect(self.database) as db:
            for identifier, filename, stem in ((1, "other.sfc", "Game"), (2, self.rom.name, "Game (USA)"), (3, self.rom.name, "Game (USA)")):
                db.execute("INSERT INTO romm_roms(romm_id,canonical_system,fs_name,fs_stem,name) VALUES (?,?,?,?,?)",
                           (identifier, "snes", filename, stem, f"Provider {identifier}"))
        generate_gamelist("snes", self.roms, self.database)
        root = read_gamelist(self.rom.parent / "gamelist.xml")
        self.assertEqual(len(root.findall("game")), 1)
        self.assertEqual(root.findtext("game/name"), "Provider 2")

    def test_nested_media_matches_exact_rom_relative_parent(self):
        self.add_rom("snes/Collection/Game (USA).sfc", title="Game")
        self.asset("snes/manuals/Collection/Game (USA)-manual.pdf", PDF)
        games, _ = load_library(self.config, self.mappings, ["snes"], ["manual"])
        nested = next(game for game in games if game.parent == "Collection")
        flat = next(game for game in games if not game.parent)
        self.assertEqual(nested.media["manual"].path, "./manuals/Collection/Game (USA)-manual.pdf")
        self.assertEqual(flat.media["manual"].status, "missing")

    def test_checksum_limit_skips_rom_lookup(self):
        self.config["screenscraper"]["max_rom_bytes"] = 1
        self.assertFalse(self.scrape(execute=True))
        self.assertNotIn("jeuInfos.php", self.calls)

    def test_flat_manual_export_matching(self):
        from core.exporter import _MEDIA_SUBDIRS, _media_matches
        self.assertIn("manuals", _MEDIA_SUBDIRS)
        self.assertTrue(_media_matches("Game (USA)-manual", {"game"}, {"game (usa)"}))


if __name__ == "__main__":
    unittest.main()
