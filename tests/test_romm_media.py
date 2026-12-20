"""ROMM proxy acquisition tests; credentials and HTTP are disposable fixtures."""

from contextlib import redirect_stdout
import io
import gzip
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
from core.media_provider import ScraperError
from core.romm_media import RommMedia, extract_media, resource_path
from core.romm_sync import _flatten_rom
from tools.scrape_media import run_scrape_media


PNG = b"\x89PNG\r\n\x1a\n" + b"fixture image" * 4
MP4 = b"\x00\x00\x00\x20ftypisom" + b"fixture video" * 4
PDF = b"%PDF-1.4\nfixture manual\n%%EOF\n"


class RommMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.roms = self.root / "roms"
        self.system = self.roms / "snes"
        self.system.mkdir(parents=True)
        self.rom = self.system / "Game (USA).zip"
        self.rom.write_bytes(b"A disposable ROM file")
        self.database = self.root / "inventory.sqlite"
        with InventoryDatabase(self.database) as db:
            db.initialize()
            db.connection.execute("INSERT INTO roms(system,title,filename,path,relative_path) VALUES (?,?,?,?,?)",
                                  ("snes", "Game", self.rom.name, str(self.rom), "snes/" + self.rom.name))
            db.commit()
        self.config = {"_config_dir": str(self.root), "paths": {
            "roms": str(self.roms), "database": str(self.database)}, "romm": {}}
        self.mappings = {"snes": {"nas": "snes"}}
        self.calls = []
        self.data = {"id": 7, "platform_slug": "snes", "fs_name": self.rom.name,
                     "fs_path": "snes", "fs_size_bytes": self.rom.stat().st_size,
                     "name": "ROMM Game", "summary": "A description; with punctuation.",
                     "is_identified": True, "metadatum": {"developers": ["Dev"], "publishers": ["Pub"],
                     "average_rating": 80, "player_count": 2, "genres": ["Role-playing"]},
                     "path_cover_large": "/assets/romm/resources/roms/4/7/cover/big.png?ts=123",
                     "url_cover": "https://upstream.invalid/cover.png?token=must-not-use",
                     "merged_screenshots": ["/assets/romm/resources/roms/4/7/screenshots/0.png"],
                     "path_manual": "/assets/romm/resources/roms/4/7/manual/manual.pdf",
                     "path_video": "roms/4/7/video/video.mp4",
                     "ss_metadata": {"manual_url": "https://upstream.invalid/?sspassword=must-not-cache",
                                     "marquee_path": "roms/4/7/marquee/marquee.png"}}

    def transport(self, request):
        self.assertEqual(request.url.host, "romm.test")
        self.assertEqual(request.headers.get("Authorization"), "Bearer fixture-token")
        self.calls.append((request.method, request.url.path))
        if request.url.path == "/api/roms":
            return httpx.Response(200, json={"items": [self.data], "total": 1})
        if request.url.path == "/api/roms/7":
            return httpx.Response(200, json=self.data)
        if "/manual/" in request.url.path:
            return httpx.Response(200, content=PDF)
        if "/video/" in request.url.path:
            return httpx.Response(200, content=MP4)
        return httpx.Response(200, content=PNG)

    def cache(self):
        with InventoryDatabase(self.database) as db:
            db.initialize()
            db.upsert_romm_rom(_flatten_rom(self.data, {"snes": "snes"}, 1))
            db.commit()

    def scrape(self, **kwargs):
        client = httpx.Client(transport=httpx.MockTransport(self.transport))
        self.addCleanup(client.close)
        with patch("tools.romm_media.httpx.Client", return_value=client), patch.dict(
            os.environ, {"ROMM_URL": "https://romm.test", "ROMM_TOKEN": "fixture-token"}, clear=True
        ), redirect_stdout(io.StringIO()) as output:
            result = run_scrape_media(self.config, self.mappings, systems=["snes"],
                                     types=["image", "screenshot", "marquee", "video", "manual"], **kwargs)
        return result, output.getvalue()

    def test_default_romm_downloads_all_types_and_text_without_ss_credentials(self):
        result, output = self.scrape(execute=True)
        self.assertTrue(result, output)
        xml = ET.parse(self.system / "gamelist.xml").getroot()
        for kind in ["image", "screenshot", "marquee", "video", "manual"]:
            self.assertTrue((self.system / xml.findtext("game/" + kind)).is_file(), kind)
        self.assertEqual(xml.findtext("game/desc"), self.data["summary"])
        self.assertEqual(xml.findtext("game/developer"), "Dev")
        self.assertEqual(xml.findtext("game/publisher"), "Pub")
        self.assertEqual(xml.findtext("game/rating"), "0.80")
        self.assertTrue(all(method == "GET" for method, _ in self.calls))
        with sqlite3.connect(self.database) as db:
            value = db.execute("SELECT media_json FROM romm_roms").fetchone()[0]
        self.assertNotIn("must-not-cache", value)
        self.assertNotIn("upstream", value)
        before = (self.system / "gamelist.xml").read_bytes()
        calls = len(self.calls)
        self.assertTrue(self.scrape(execute=True)[0])
        self.assertEqual(calls, len(self.calls))
        self.assertEqual(before, (self.system / "gamelist.xml").read_bytes())

    def add_other_rom(self, name="Other.zip"):
        other = self.system / name
        other.write_bytes(b"Another disposable ROM")
        with InventoryDatabase(self.database) as db:
            db.connection.execute("INSERT INTO roms(system,title,filename,path,relative_path) VALUES (?,?,?,?,?)",
                                  ("snes", "Other", name, str(other), "snes/" + name))
            db.commit()
        return other

    def test_single_rom_download_preserves_sibling_xml_and_ignores_other_games(self):
        self.add_other_rom()
        xml = self.system / "gamelist.xml"
        xml.write_text('<gameList><game custom="keep"><path>./Other.zip</path><desc>My notes</desc></game></gameList>')
        result, output = self.scrape(execute=True, rom_file=self.rom)
        self.assertTrue(result, output)
        entries = ET.parse(xml).getroot().findall("game")
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0].get("custom"), "keep")
        self.assertEqual(entries[0].findtext("desc"), "My notes")
        self.assertFalse(any("Other" in path for _, path in self.calls))
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM romm_roms").fetchone()[0], 1)

    def test_root_relative_single_rom_preview_does_not_write(self):
        self.add_other_rom()
        self.cache()
        before = self.database.read_bytes()
        result, output = self.scrape(rom_file="snes/" + self.rom.name)
        self.assertTrue(result, output)
        self.assertNotIn("Other.zip", output)
        self.assertEqual(before, self.database.read_bytes())
        self.assertEqual(self.calls, [])
        self.assertFalse((self.system / "gamelist.xml").exists())

    def test_single_rom_does_not_check_files_in_unrelated_systems(self):
        from core.media import safe_path

        self.mappings["nes"] = {"nas": "nes"}
        with InventoryDatabase(self.database) as db:
            db.connection.execute("INSERT INTO roms(system,title,filename,path,relative_path) VALUES (?,?,?,?,?)",
                                  ("nes", "Unrelated", "Unrelated.zip", str(self.roms / "nes/Unrelated.zip"), "nes/Unrelated.zip"))
            db.commit()

        def checked_path(root, relative):
            self.assertNotEqual(Path(relative).parts[0], "nes", "Single-ROM checks must not access other NAS system folders")
            return safe_path(root, relative)

        with patch("core.media_library.safe_path", side_effect=checked_path):
            result, output = self.scrape(rom_file=self.rom)
        self.assertTrue(result, output)
        self.assertIn("OFFLINE PLAN", output)
        self.assertIn("image: missing", output)

    def test_invalid_single_rom_never_mutates_database_or_contacts_romm(self):
        untracked = self.system / "Untracked.zip"
        untracked.write_bytes(b"not inventoried")
        link = self.system / "Link.zip"
        link.symlink_to(self.rom)
        before = self.database.read_bytes()
        for target in [self.root / "outside.zip", "../outside.zip", "snes/Missing.zip", untracked, link]:
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.scrape(execute=True, rom_file=target)
        self.assertEqual(before, self.database.read_bytes())
        self.assertEqual(self.calls, [])

    def test_single_rom_keeps_collision_detection_for_unselected_sibling(self):
        self.add_other_rom(self.rom.stem + ".sfc")
        result, output = self.scrape(execute=True, rom_file=self.rom)
        self.assertIn("ambiguous", output.lower())
        self.assertFalse((self.system / "images").exists())

    def test_offline_plan_reads_cache_without_network_or_writes(self):
        self.cache()
        before = self.database.read_bytes()
        result, output = self.scrape()
        self.assertTrue(result)
        self.assertIn("available in ROMM cache", output)
        self.assertEqual(self.calls, [])
        self.assertEqual(before, self.database.read_bytes())
        self.assertFalse((self.system / "gamelist.xml").exists())

    def test_lookup_refreshes_detail_without_mutating_cache(self):
        self.cache()
        before = self.database.read_bytes()
        self.assertTrue(self.scrape(lookup=True)[0])
        self.assertEqual(self.calls, [("GET", "/api/roms/7")])
        self.assertEqual(before, self.database.read_bytes())
        self.assertFalse((self.system / "gamelist.xml").exists())

    def test_missing_remote_video_is_not_replaced_with_youtube(self):
        self.data.pop("path_video")
        self.data["youtube_video_id"] = "not-a-download"
        result, output = self.scrape(execute=True)
        self.assertTrue(result, output)
        self.assertIn("video: not available in ROMM", output)
        self.assertNotIn("upstream.invalid", output)
        self.assertIsNone(ET.parse(self.system / "gamelist.xml").getroot().find("game/video"))

    def test_auth_failure_stops_without_exposing_token(self):
        with patch.object(self, "transport", return_value=httpx.Response(401)):
            result, output = self.scrape(execute=True)
        self.assertFalse(result)
        self.assertIn("STOP", output)
        self.assertNotIn("fixture-token", output)

    def test_external_urls_and_redirects_never_receive_bearer_token(self):
        client = httpx.Client(transport=httpx.MockTransport(self.transport))
        self.addCleanup(client.close)
        provider = RommMedia("https://romm.test", "fixture-token", client)
        with self.assertRaisesRegex(ScraperError, "External"):
            provider.download("image", {"path": "https://other.test/assets/romm/resources/roms/1/cover.png"}, self.root / "unsafe", 1024)
        self.assertEqual(self.calls, [])
        original = self.transport
        def redirect(request):
            if request.url.path.startswith("/api/"):
                return original(request)
            self.calls.append((request.method, request.url.path))
            return httpx.Response(302, headers={"Location": "https://other.test/steal"})
        with patch.object(self, "transport", side_effect=redirect):
            self.data["path_cover_large"] = "/assets/romm/resources/roms/4/7/cover/big.png"
            result, output = self.scrape(execute=True)
        self.assertFalse(result)
        self.assertNotIn("fixture-token", output)
        self.assertFalse(list(self.roms.rglob("*.part")))

    def test_gzip_wrapped_resource_is_validated_and_decoded(self):
        client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=gzip.compress(PDF))))
        self.addCleanup(client.close)
        provider = RommMedia("https://romm.test", "fixture-token", client)
        saved = provider.download("manual", {"path": "/assets/romm/resources/roms/4/7/manual/manual.pdf"}, self.root / "manual", 1024)
        self.assertEqual(saved.read_bytes(), PDF)

    def test_gzip_inflation_limit_and_truncation_do_not_publish_files(self):
        for contents, limit in [(gzip.compress(PDF * 1000), 1024), (gzip.compress(PDF)[:-5], 1024)]:
            with self.subTest(limit=limit, compressed_bytes=len(contents)):
                client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, content=contents)))
                self.addCleanup(client.close)
                provider = RommMedia("https://romm.test", "fixture-token", client)
                with self.assertRaises(ScraperError):
                    provider.download("manual", {"path": "/assets/romm/resources/roms/4/7/manual/manual.pdf"}, self.root / "bad", limit)
                self.assertFalse((self.root / "bad.pdf").exists())
                self.assertFalse(list(self.root.glob("*.part")))

    def test_exact_filename_not_title_is_required(self):
        self.data["fs_name"] = "Game (Europe).zip"
        result, output = self.scrape(execute=True)
        self.assertTrue(result)
        self.assertIn("No exact ROMM association", output)
        self.assertFalse(list(self.system.glob("images/*")))

    def test_duplicate_server_records_fail_safely(self):
        self.cache()
        with InventoryDatabase(self.database) as db:
            other = {**self.data, "id": 8}
            db.upsert_romm_rom(_flatten_rom(other, {"snes": "snes"}, 1))
            db.commit()
        result, output = self.scrape(execute=True)
        self.assertFalse(result)
        self.assertIn("Multiple ROMM records", output)
        self.assertEqual(self.calls, [])

    def test_file_size_mismatch_rejected(self):
        self.data["fs_size_bytes"] = 123456
        result, output = self.scrape(execute=True)
        self.assertFalse(result)
        self.assertIn("file size differs", output)

    def test_media_extraction_ignores_provider_urls_and_normalizes_resource_paths(self):
        media = extract_media(self.data)
        self.assertEqual(media["video"]["path"], "/assets/romm/resources/roms/4/7/video/video.mp4")
        self.assertNotIn("?", media["image"]["path"])
        for path in ["https://provider.test/manual.pdf", "/assets/romm/resources/../secret", "/assets/romm/resources/%2e%2e/secret"]:
            self.assertIsNone(resource_path(path))

    def test_old_database_migration_preserves_existing_cache(self):
        old = self.root / "old.sqlite"
        # Start from the actual previous schema, with only the new columns removed.
        from core.database import SCHEMA
        old_schema = SCHEMA
        for line in ("    media_json        TEXT,\n", "    fs_path           TEXT,\n", "    fs_size_bytes     INTEGER,\n", "    sha1_hash         TEXT,\n"):
            old_schema = old_schema.replace(line, "")
        with sqlite3.connect(old) as db:
            db.executescript(old_schema)
            db.execute("INSERT INTO romm_roms(romm_id,fs_name) VALUES(9,'Legacy.zip')")
        with InventoryDatabase(old) as db:
            db.initialize()
            self.assertEqual(db.connection.execute("SELECT fs_name FROM romm_roms WHERE romm_id=9").fetchone()[0], "Legacy.zip")
            columns = {r[1] for r in db.connection.execute("PRAGMA table_info(romm_roms)")}
            self.assertTrue({"media_json", "fs_path", "fs_size_bytes", "sha1_hash"} <= columns)

    def test_media_rows_from_a_misconfigured_inventory_are_not_games(self):
        path = self.system / "images/Game (USA)-image.png"
        path.parent.mkdir()
        path.write_bytes(PNG)
        with sqlite3.connect(self.database) as db:
            db.execute("INSERT INTO roms(system,title,filename,path,relative_path) VALUES (?,?,?,?,?)",
                       ("snes", "Game -image", path.name, str(path), "snes/images/" + path.name))
        self.cache()
        self.assertTrue(self.scrape(execute=True)[0])
        xml = ET.parse(self.system / "gamelist.xml").getroot()
        self.assertEqual(len(xml.findall("game")), 1)
        before = (self.system / "gamelist.xml").read_bytes()
        self.assertTrue(self.scrape(execute=True)[0])
        self.assertEqual(before, (self.system / "gamelist.xml").read_bytes())


if __name__ == "__main__":
    unittest.main()
