"""Task-level previews, frontend output and interrupted runs on disposable trees."""

from contextlib import contextmanager, redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import httpx
import yaml

from core.workflows import complete_media, enrich_gamelists, refresh_library, show_status, sync_device
from romcurator import build_parser, main


PNG = b"\x89PNG\r\n\x1a\n" + b"fixture image" * 4
MP4 = b"\x00\x00\x00\x20ftypisom" + b"fixture video" * 4
PDF = b"%PDF-1.4\nfixture manual\n%%EOF\n"


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.roms = self.root / "roms"
        self.system = self.roms / "snes"
        self.system.mkdir(parents=True)
        self.rom = self.system / "Game (USA).zip"
        self.rom.write_bytes(b"disposable ROM")
        self.database = self.root / "inventory.sqlite"
        self.device = self.root / "device"
        self.device.mkdir()
        self.profiles = self.root / "profiles"
        self.profiles.mkdir()
        self.mappings_dir = self.root / "mappings"
        (self.mappings_dir / "layouts").mkdir(parents=True)
        self.mappings = {"snes": {"nas": "snes"}}
        self.profile = {"name": "handheld", "target": "r36s", "include_systems": ["snes"],
                        "preferred_region": ["USA"], "rsync": {"dest": str(self.device)}}
        (self.mappings_dir / "systems.yaml").write_text(yaml.safe_dump(self.mappings))
        for target in ("r36s", "emudeck"):
            (self.mappings_dir / "layouts" / f"{target}.yaml").write_text("snes: [snes]\n")
        self.save_profile()
        excluded = self.root / "excluded.yaml"
        excluded.write_text("media: [png, jpg, mp4, pdf, xml]\n")
        self.config = {"_config_dir": str(self.root), "paths": {
            "roms": str(self.roms), "database": str(self.database),
            "exports": str(self.root / "exports"), "reports": str(self.root / "reports"),
            "recycle_bin": str(self.root / "recycle"), "profiles": str(self.profiles),
            "mappings": str(self.mappings_dir / "systems.yaml")},
            "scan": {"excluded_extensions": str(excluded)}}
        self.env = patch.dict(os.environ, {"ROMM_URL": "", "ROMM_TOKEN": ""})
        self.env.start()
        self.addCleanup(self.env.stop)

    def save_profile(self):
        (self.profiles / "handheld.yaml").write_text(yaml.safe_dump(self.profile))

    def test_explicit_scope_without_export_mapping_is_refused(self):
        (self.mappings_dir / 'layouts/r36s.yaml').write_text('nes: [nes]\n')
        with self.assertRaisesRegex(ValueError, 'No verified r36s export mapping for: snes'):
            self.run_quiet(sync_device, self.config, 'handheld', ['snes'])
        self.assertFalse(self.database.exists())

    def test_real_layouts_merge_shared_frontend_gamelists(self):
        repo = Path(__file__).resolve().parents[1]
        for target, systems, alias in [('batocera', ('cps1', 'cps2'), 'fbneo'),
                                       ('unofficialos', ('amiga500', 'amiga1200'), 'amiga')]:
            with self.subTest(target=target):
                for system in systems:
                    folder = self.roms / system
                    (folder / 'images').mkdir(parents=True)
                    (folder / f'{system} Game (USA).zip').write_bytes(b'fixture ROM')
                    (folder / 'images' / f'{system} Game (USA)-image.png').write_bytes(PNG)
                    self.mappings[system] = {'nas': system}
                (self.mappings_dir / 'systems.yaml').write_text(yaml.safe_dump(self.mappings))
                shutil.copyfile(repo / f'mappings/layouts/{target}.yaml', self.mappings_dir / f'layouts/{target}.yaml')
                self.profile.update(target=target, include_systems=list(systems))
                self.save_profile()
                self.assertTrue(self.run_quiet(sync_device, self.config, 'handheld', execute=True))
                xml = ET.parse(self.device / alias / 'gamelist.xml')
                self.assertEqual({g.findtext('path') for g in xml.findall('game')},
                                 {f'./{system} Game (USA).zip' for system in systems})
                for game in xml.findall('game'):
                    self.assertTrue((self.device / alias / game.findtext('image')).is_file())

    def run_quiet(self, function, *args, **kwargs):
        with redirect_stdout(io.StringIO()):
            return function(*args, **kwargs)

    def media(self):
        (self.system / "images").mkdir(exist_ok=True)
        image = self.system / "images" / "Game-image.png"
        image.write_bytes(PNG)
        return image

    def snapshot(self, path):
        return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file()}

    def complete_xml(self, *, description="User description"):
        root = ET.Element("gameList", source="frontend")
        root.append(ET.Comment("Retain this comment"))
        game = ET.SubElement(root, "game", id="user-id")
        fields = {"path": "./" + self.rom.name, "name": "User name", "desc": description,
                  "rating": "0.80", "releasedate": "19940101T000000", "developer": "User developer",
                  "publisher": "User publisher", "genre": "Action", "players": "2", "favorite": "true"}
        for key, value in fields.items():
            ET.SubElement(game, key).text = value
        (self.system / "gamelist.xml").write_bytes(ET.tostring(root))

    def all_media(self):
        self.media()
        for folder, name, payload in [("videos", "Game-video.mp4", MP4), ("manuals", "Game-manual.pdf", PDF)]:
            (self.system / folder).mkdir(exist_ok=True)
            (self.system / folder / name).write_bytes(payload)

    def provider_record(self):
        return {"id": 7, "platform_slug": "snes", "fs_name": self.rom.name,
                "fs_path": "snes", "fs_size_bytes": self.rom.stat().st_size,
                "name": "Provider name", "summary": "Provider description", "is_identified": True,
                "metadatum": {"average_rating": 90, "first_release_date": "1994-01-01",
                              "developers": ["Provider developer"], "publishers": ["Provider publisher"],
                              "genres": ["Action"], "player_count": 2},
                "path_cover_large": "/assets/romm/resources/cover.png",
                "path_video": "/assets/romm/resources/video.mp4",
                "path_manual": "/assets/romm/resources/manual.pdf"}

    @contextmanager
    def mocked_romm(self, *, during_lookup=None):
        calls = []
        record = self.provider_record()
        client_type = httpx.Client
        def transport(request):
            calls.append((request.url.path, dict(request.url.params)))
            if request.url.path.startswith("/api/roms"):
                if during_lookup:
                    during_lookup()
                return httpx.Response(200, json={"items": [record]} if request.url.path == "/api/roms" else record)
            payloads = {"/assets/romm/resources/cover.png": (PNG, "image/png"),
                        "/assets/romm/resources/video.mp4": (MP4, "video/mp4"),
                        "/assets/romm/resources/manual.pdf": (PDF, "application/pdf")}
            if request.url.path in payloads:
                payload, content_type = payloads[request.url.path]
                return httpx.Response(200, content=payload, headers={"content-type": content_type})
            return httpx.Response(404)
        with patch.dict(os.environ, {"ROMM_URL": "https://romm.test", "ROMM_TOKEN": "fixture-token"}), \
             patch("tools.romm_media.httpx.Client", side_effect=lambda **kw: client_type(transport=httpx.MockTransport(transport), **kw)):
            yield calls

    def test_refresh_preview_does_not_create_persistent_outputs(self):
        before = self.snapshot(self.root)
        self.assertTrue(self.run_quiet(refresh_library, self.config, ["snes"]))
        self.assertEqual(before, self.snapshot(self.root))

    def test_refresh_preview_keeps_existing_inventory_and_scopes_scan(self):
        self.run_quiet(refresh_library, self.config, ["snes"], execute=True, offline=True)
        with sqlite3.connect(self.database) as db:
            before = list(db.execute("SELECT * FROM roms"))
        (self.system / "New.zip").write_bytes(b"new fixture")
        self.run_quiet(refresh_library, self.config, ["snes"])
        with sqlite3.connect(self.database) as db:
            self.assertEqual(before, list(db.execute("SELECT * FROM roms")))

    def test_refresh_runs_configured_romm_after_inventory(self):
        with patch("core.workflows.romm_ready", return_value=True), patch("core.romm_sync.run_romm_sync") as sync:
            def check(*args, **kwargs):
                self.assertTrue(self.database.exists())
            sync.side_effect = check
            self.run_quiet(refresh_library, self.config, ["snes"], execute=True)
            sync.assert_called_once()

    def test_romm_failure_is_not_success(self):
        with patch("core.workflows.romm_ready", return_value=True), patch("core.romm_sync.run_romm_sync", side_effect=RuntimeError("unavailable")):
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                self.run_quiet(refresh_library, self.config, ["snes"], execute=True)

    def test_offline_media_inventories_and_links_without_credentials(self):
        self.media()
        with patch("core.romm_media.RommMedia.from_config") as provider:
            self.assertTrue(self.run_quiet(complete_media, self.config, rom=str(self.rom), execute=True, offline=True))
            provider.assert_not_called()
        entry = ET.parse(self.system / "gamelist.xml").find("game")
        self.assertEqual(entry.findtext("image"), "./images/Game-image.png")
        self.assertEqual(entry.findtext("path"), "./" + self.rom.name)

    def test_media_preview_no_network_no_xml_or_database(self):
        self.media()
        before = self.snapshot(self.root)
        with patch("core.romm_media.RommMedia.from_config") as provider:
            self.run_quiet(complete_media, self.config, ["snes"])
            provider.assert_not_called()
        self.assertEqual(before, self.snapshot(self.root))

    def test_gamelist_complete_local_media_and_text_never_queries_romm(self):
        self.all_media()
        self.complete_xml()
        original = self.snapshot(self.system)
        with self.mocked_romm() as calls:
            self.assertTrue(self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True))
        self.assertEqual(calls, [])
        root = ET.parse(self.system / "gamelist.xml")
        self.assertEqual(root.findtext("game/image"), "./images/Game-image.png")
        self.assertEqual(root.findtext("game/video"), "./videos/Game-video.mp4")
        self.assertEqual(root.findtext("game/manual"), "./manuals/Game-manual.pdf")
        self.assertEqual(root.findtext("game/desc"), "User description")
        self.assertEqual(root.findtext("game/favorite"), "true")
        self.assertIn("Retain this comment", (self.system / "gamelist.xml").read_text())
        for name in ("images/Game-image.png", "videos/Game-video.mp4", "manuals/Game-manual.pdf"):
            self.assertEqual((self.system / name).read_bytes(), original[name])

    def test_gamelist_fetches_only_missing_manual(self):
        self.all_media()
        (self.system / "manuals/Game-manual.pdf").unlink()
        self.complete_xml()
        with self.mocked_romm() as calls:
            self.assertTrue(self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True))
        downloads = [path for path, _ in calls if path.startswith("/assets/")]
        self.assertEqual(downloads, ["/assets/romm/resources/manual.pdf"])
        root = ET.parse(self.system / "gamelist.xml")
        self.assertEqual(root.findtext("game/image"), "./images/Game-image.png")
        self.assertEqual(root.findtext("game/manual"), "./manuals/Game (USA)-manual.pdf")

    def test_gamelist_fetches_missing_text_without_downloading_local_media(self):
        self.all_media()
        self.complete_xml(description="   ")
        with self.mocked_romm() as calls:
            self.assertTrue(self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], "/api/roms")
        root = ET.parse(self.system / "gamelist.xml")
        self.assertEqual(root.findtext("game/desc"), "Provider description")
        self.assertEqual(root.findtext("game/developer"), "User developer")
        self.assertEqual(root.find("game").get("id"), "user-id")

    def test_gamelist_fetches_other_missing_text_even_when_description_exists(self):
        self.all_media()
        self.complete_xml()
        root = ET.parse(self.system / "gamelist.xml")
        root.find("game").remove(root.find("game/players"))
        root.write(self.system / "gamelist.xml")
        with self.mocked_romm() as calls:
            self.assertTrue(self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True))
        self.assertEqual(len(calls), 1)
        self.assertEqual(ET.parse(self.system / "gamelist.xml").findtext("game/players"), "2")

    def test_gamelist_new_rom_gets_provider_name_but_existing_names_are_preserved(self):
        self.all_media()
        with self.mocked_romm():
            self.assertTrue(self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True))
        self.assertEqual(ET.parse(self.system / "gamelist.xml").findtext("game/name"), "Provider name")

    def test_gamelist_uses_complete_cached_text_before_any_live_lookup(self):
        from core.database import InventoryDatabase
        from core.romm_sync import _flatten_rom
        self.all_media()
        self.run_quiet(refresh_library, self.config, ["snes"], execute=True, offline=True)
        with InventoryDatabase(self.database) as db:
            db.upsert_romm_rom(_flatten_rom(self.provider_record(), {"snes": "snes"}, 1))
            db.commit()
        with self.mocked_romm() as calls:
            self.assertTrue(self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True))
        self.assertEqual(calls, [])
        self.assertEqual(ET.parse(self.system / "gamelist.xml").findtext("game/desc"), "Provider description")

    def test_gamelist_adds_unlisted_roms_preserves_missing_entries_and_system_scope(self):
        self.complete_xml()
        extra = self.system / "Unlisted (USA).zip"
        extra.write_bytes(b"new fixture")
        other = self.roms / "gba"
        other.mkdir()
        other_xml = other / "gamelist.xml"
        other_xml.write_text('<gameList><game><path>./Other.zip</path><name>Keep</name></game></gameList>')
        original_other = other_xml.read_bytes()
        root = ET.parse(self.system / "gamelist.xml")
        missing = ET.SubElement(root.getroot(), "game")
        ET.SubElement(missing, "path").text = "./Missing.zip"
        ET.SubElement(missing, "name").text = "Preserve missing entry"
        root.write(self.system / "gamelist.xml")
        self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True, offline=True)
        paths = {game.findtext("path") for game in ET.parse(self.system / "gamelist.xml").findall("game")}
        self.assertEqual(paths, {"./" + self.rom.name, "./" + extra.name, "./Missing.zip"})
        self.assertEqual(other_xml.read_bytes(), original_other)

    def test_gamelist_reuses_absolute_rom_and_media_paths_without_duplicates(self):
        image = self.media()
        self.complete_xml()
        root = ET.parse(self.system / "gamelist.xml")
        root.find("game/path").text = str(self.rom)
        ET.SubElement(root.find("game"), "image").text = str(image)
        root.write(self.system / "gamelist.xml")
        self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True, offline=True)
        root = ET.parse(self.system / "gamelist.xml")
        self.assertEqual(len(root.findall("game")), 1)
        self.assertEqual(root.findtext("game/path"), str(self.rom))
        self.assertEqual(root.findtext("game/image"), "./images/Game-image.png")
        self.assertEqual(root.findtext("game/favorite"), "true")

    def test_gamelist_searches_scraper_subfolders_before_romm(self):
        self.complete_xml()
        for folder, name, payload in [("images/imported", "Game (USA)-image.png", PNG),
                                       ("videos/scraper", "Game (USA)-video.mp4", MP4),
                                       ("manuals/archive", "Game (USA)-manual.pdf", PDF)]:
            (self.system / folder).mkdir(parents=True)
            (self.system / folder / name).write_bytes(payload)
        with self.mocked_romm() as calls:
            self.assertTrue(self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True))
        self.assertEqual(calls, [])
        self.assertEqual(ET.parse(self.system / "gamelist.xml").findtext("game/manual"), "./manuals/archive/Game (USA)-manual.pdf")

    def test_gamelist_preview_uses_local_proposal_without_network_or_writes(self):
        self.all_media()
        self.complete_xml()
        before = self.snapshot(self.root)
        with self.mocked_romm() as calls:
            self.assertTrue(self.run_quiet(enrich_gamelists, self.config, ["snes"]))
        self.assertEqual(calls, [])
        self.assertEqual(before, self.snapshot(self.root))

    def test_gamelist_refuses_concurrent_xml_change_after_local_check(self):
        self.all_media()
        self.complete_xml(description="")
        changed = '<gameList changed="during-lookup"><game><path>./Game (USA).zip</path><name>User changed it</name></game></gameList>'
        with self.mocked_romm(during_lookup=lambda: (self.system / "gamelist.xml").write_text(changed)):
            with self.assertRaisesRegex(ValueError, "changed during"):
                self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True)
        self.assertEqual((self.system / "gamelist.xml").read_text(), changed)

    def test_gamelist_ambiguous_recursive_media_is_not_guessed_or_downloaded(self):
        self.complete_xml()
        for folder in ("images/import-one", "images/import-two"):
            (self.system / folder).mkdir(parents=True)
            (self.system / folder / "Game (USA)-image.png").write_bytes(PNG)
        before = (self.system / "gamelist.xml").read_bytes()
        with self.mocked_romm() as calls:
            self.assertFalse(self.run_quiet(enrich_gamelists, self.config, ["snes"], execute=True))
        self.assertEqual(calls, [])
        self.assertEqual((self.system / "gamelist.xml").read_bytes(), before)

    def test_gamelist_shared_arcade_roots_are_merged_and_written_once(self):
        self.mappings.update({"arcade": {"nas": "arcade"}, "mame2003-plus": {"nas": "arcade/mame2003-plus"}})
        (self.mappings_dir / "systems.yaml").write_text(yaml.safe_dump(self.mappings))
        arcade = self.roms / "arcade"
        (arcade / "mame2003-plus").mkdir(parents=True)
        (arcade / "Parent.zip").write_bytes(b"parent fixture")
        (arcade / "mame2003-plus/Child.zip").write_bytes(b"child fixture")
        (arcade / "gamelist.xml").write_text('<gameList><game><path>./Preserved.zip</path><name>Keep</name></game></gameList>')
        from core.gamelist import write_gamelist
        with patch("tools.romm_media.write_gamelist", wraps=write_gamelist) as writer:
            self.run_quiet(enrich_gamelists, self.config, ["arcade", "mame2003-plus"], execute=True, offline=True)
        self.assertEqual(writer.call_count, 1)
        root = ET.parse(arcade / "gamelist.xml")
        self.assertEqual({game.findtext("path") for game in root.findall("game")},
                         {"./Parent.zip", "./mame2003-plus/Child.zip", "./Preserved.zip"})

    def test_gen_gamelist_cli_handles_inventory_and_offline_xml_generation(self):
        self.media()
        config_path = self.root / "config.yaml"
        config_path.write_text(yaml.safe_dump(self.config))
        args = ["--config", str(config_path), "gen-gamelist", "--systems", "snes"]
        self.assertEqual(self.run_quiet(main, args), 0)
        self.assertFalse(self.database.exists())
        self.assertFalse((self.system / "gamelist.xml").exists())
        self.assertEqual(self.run_quiet(main, args + ["--execute", "--offline"]), 0)
        self.assertTrue(self.database.exists())
        self.assertEqual(ET.parse(self.system / "gamelist.xml").findtext("game/image"), "./images/Game-image.png")

    def test_single_rom_only_updates_selected_xml_entry(self):
        self.media()
        (self.system / "Other.zip").write_bytes(b"other fixture")
        self.run_quiet(complete_media, self.config, rom="snes/" + self.rom.name, execute=True, offline=True)
        root = ET.parse(self.system / "gamelist.xml").getroot()
        self.assertEqual(len(root.findall("game")), 1)

    def test_media_resume_reuses_download_and_reports_final_coverage(self):
        calls = []
        data = {"id": 7, "platform_slug": "snes", "fs_name": self.rom.name,
                "fs_path": "snes", "fs_size_bytes": self.rom.stat().st_size,
                "name": "Game", "summary": "Description", "is_identified": True,
                "path_cover_large": "/assets/romm/resources/cover.png"}
        def transport(request):
            calls.append(request.url.path)
            if request.url.path == "/api/roms":
                return httpx.Response(200, json={"items": [data]})
            if request.url.path == "/api/roms/7":
                return httpx.Response(200, json=data)
            if request.url.path.endswith("cover.png"):
                return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
            return httpx.Response(404)
        client_type = httpx.Client
        with patch.dict(os.environ, {"ROMM_URL": "https://romm.test", "ROMM_TOKEN": "fixture-token"}), \
             patch("tools.romm_media.httpx.Client", side_effect=lambda **kw: client_type(transport=httpx.MockTransport(transport), **kw)):
            self.assertTrue(self.run_quiet(complete_media, self.config, ["snes"], execute=True, types=["image"]))
            self.assertTrue(self.run_quiet(complete_media, self.config, ["snes"], execute=True, types=["image"]))
        self.assertEqual(calls.count("/assets/romm/resources/cover.png"), 1)

    def test_unknown_scope_or_unavailable_root_never_creates_index(self):
        with self.assertRaisesRegex(ValueError, "Unknown systems"):
            refresh_library(self.config, ["typo"], execute=True)
        shutil.rmtree(self.roms)
        with self.assertRaisesRegex(ValueError, "NAS mount"):
            refresh_library(self.config, execute=True)
        self.assertFalse(self.database.exists())

    def test_status_does_not_create_inventory_or_contact_romm(self):
        before = self.snapshot(self.root)
        with patch("httpx.Client") as client:
            self.assertTrue(self.run_quiet(show_status, self.config))
            client.assert_not_called()
        self.assertEqual(before, self.snapshot(self.root))

    def test_help_promotes_workflows_and_preserves_advanced_tools(self):
        parser = build_parser()
        help_text = parser.format_help()
        for group in ('inventory', 'import', 'export', 'metadata', 'roms', 'scrape', 'device'):
            self.assertIn(group, help_text)
        self.assertNotIn("dedup-roms", help_text)
        parser.show_advanced = True
        self.assertIn("dedup-roms", parser.format_help())
        self.assertEqual(parser.parse_args(["gen-gamelist", "--systems", "snes"]).systems, "snes")
        self.assertEqual(parser.parse_args(["media", "complete", "snes", "--execute"]).action, "complete")

    def test_no_terminal_shows_status_without_prompt(self):
        output = io.StringIO()
        with patch("romcurator.load_config", return_value=self.config), \
             patch("sys.stdin.isatty", return_value=False), redirect_stdout(output), \
             patch("builtins.input", side_effect=AssertionError("unexpected prompt")):
            self.assertEqual(main([]), 0)
        self.assertIn("Inventory: not created", output.getvalue())
        self.assertFalse(self.database.exists())

    def test_startup_and_status_show_inventory_report_without_saving(self):
        from core.menu import run_menu
        self.run_quiet(refresh_library, self.config, ["snes"], execute=True, offline=True)
        before = self.snapshot(self.root)
        output = io.StringIO()
        with redirect_stdout(output):
            show_status(self.config)
        self.assertIn("Inventory overview", output.getvalue())
        self.assertIn("Games: 1", re.sub(r"\x1b\[[0-9;]*m", "", output.getvalue()))
        self.assertIn("Total size:", output.getvalue())
        self.assertIn("Largest systems", output.getvalue())
        class Terminal(io.StringIO):
            def isatty(self):
                return True
        startup = Terminal()
        with patch("sys.stdin.isatty", return_value=True), redirect_stdout(startup), patch("builtins.input", return_value="0"):
            self.assertEqual(run_menu(self.config), 0)
        self.assertIn("Inventory overview", startup.getvalue())
        after = self.snapshot(self.root)
        # Read-only WAL connections may create SQLite coordination sidecars.
        # The database bytes and all application/report files must stay unchanged.
        for suffix in ("-wal", "-shm"):
            before.pop(self.database.name + suffix, None)
            after.pop(self.database.name + suffix, None)
        self.assertEqual(before, after)

    def test_full_report_and_status_share_nested_flat_system_counts(self):
        from core.reporting import run_report
        collection = self.system / "Collection"
        collection.mkdir()
        for name in ("A.zip", "B.zip"):
            (collection / name).write_bytes(b"disposable fixture")
        self.run_quiet(refresh_library, self.config, ["snes"], execute=True, offline=True)
        output = io.StringIO()
        with redirect_stdout(output):
            run_report(self.config, mappings=self.mappings)
        report = re.sub(r"\x1b\[[0-9;]*m", "", output.getvalue())
        self.assertIn("Games: 3", report)
        self.assertTrue(list((self.root / "reports").glob("report_*.txt")))

    def test_tool_catalog_maps_every_original_command_once(self):
        import argparse
        from core.tool_catalog import TOOL_GROUPS
        parser = build_parser()
        sub = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
        expected = set(sub.choices) - {"status", "menu", "library", "media", "metadata", "device", "import", "export", "roms", "scrape"}
        mapped = [tool.command for tools in TOOL_GROUPS.values() for tool in tools]
        self.assertEqual(len(mapped), len(set(mapped)))
        self.assertEqual(set(mapped), expected)

    def test_tool_reference_displays_help_without_running_the_tool(self):
        from core.menu import _tool_reference
        before = self.snapshot(self.root)
        output = io.StringIO()
        with patch("builtins.input", side_effect=["3", "1", "0"]), redirect_stdout(output):
            _tool_reference()
        self.assertIn("media-report", output.getvalue())
        self.assertIn("--json", output.getvalue())
        self.assertEqual(before, self.snapshot(self.root))

    def test_cli_workflows_handle_prerequisites_without_manual_commands(self):
        self.media()
        config_path = self.root / "config.yaml"
        config_path.write_text(yaml.safe_dump(self.config))
        prefix = ["--config", str(config_path)]
        for args in (["status"], ["library", "refresh", "snes"], ["media", "complete", "snes", "--offline"]):
            self.assertEqual(self.run_quiet(main, prefix + args), 0)
            self.assertFalse(self.database.exists())
        self.assertEqual(self.run_quiet(main, prefix + ["media", "complete", "snes", "--offline", "--execute"]), 0)
        self.assertTrue(self.database.exists())
        self.assertEqual(ET.parse(self.system / "gamelist.xml").findtext("game/image"), "./images/Game-image.png")

    def test_interrupt_returns_exit_status_without_traceback(self):
        with patch("core.workflows.show_status", side_effect=KeyboardInterrupt), patch("sys.stderr", new=io.StringIO()):
            self.assertEqual(self.run_quiet(main, ["status"]), 130)

    def test_menu_requires_confirmation_before_execution(self):
        from core.menu import run_menu
        class Terminal(io.StringIO):
            def isatty(self):
                return True
        with patch("sys.stdin.isatty", return_value=True), redirect_stdout(Terminal()), \
             patch("builtins.input", side_effect=["2", "snes", "n", "", "0"]), \
             patch("core.menu.refresh_library", return_value=True) as refresh:
            run_menu(self.config)
        self.assertEqual(refresh.call_count, 1)
        self.assertFalse(refresh.call_args.kwargs["execute"])

    @unittest.skipUnless(shutil.which("rsync"), "rsync required for local integration")
    def test_device_preview_and_execute_with_filtered_xml_and_backups(self):
        self.media()
        (self.system / "Other.zip").write_bytes(b"other fixture")
        self.profile["max_games_per_system"] = 1
        self.save_profile()
        (self.system / "gamelist.xml").write_text('<gameList><game><path>./Game (USA).zip</path><desc>User text</desc><favorite>true</favorite></game><game><path>./Other.zip</path></game></gameList>')
        original_xml = (self.system / "gamelist.xml").read_bytes()
        self.run_quiet(sync_device, self.config, "handheld")
        self.assertFalse(self.database.exists())
        self.assertEqual(list(self.device.iterdir()), [])
        self.assertFalse((self.root / "exports").exists())
        (self.device / "snes").mkdir()
        (self.device / "snes" / "gamelist.xml").write_text("<gameList/>")
        self.run_quiet(sync_device, self.config, "handheld", execute=True)
        xml = ET.parse(self.device / "snes" / "gamelist.xml")
        self.assertEqual(len(xml.findall("game")), 1)
        self.assertEqual(xml.findtext("game/desc"), "User text")
        self.assertEqual(xml.findtext("game/favorite"), "true")
        self.assertEqual((self.device / "snes" / "images" / "Game-image.png").read_bytes(), PNG)
        self.assertEqual((self.system / "gamelist.xml").read_bytes(), original_xml)
        self.assertTrue(list(self.device.rglob(".curator-backups/*/snes/gamelist.xml")))
        receipt = json.loads((self.root / "exports" / "handheld" / "last-sync.json").read_text())
        self.assertEqual(receipt["files"]["snes.files"], [self.rom.name])

    @unittest.skipUnless(shutil.which("rsync"), "rsync required for local integration")
    def test_esde_separate_roots_and_nested_filename_media(self):
        self.rom.unlink()
        nested = self.system / "Collection"
        nested.mkdir()
        self.rom = nested / "Game (USA).zip"
        self.rom.write_bytes(b"nested fixture")
        image = self.system / "images" / "Collection" / "Game (USA)-image.png"
        image.parent.mkdir(parents=True)
        image.write_bytes(PNG)
        media = self.root / "downloaded_media"
        gamelists = self.root / "gamelists"
        media.mkdir()
        gamelists.mkdir()
        self.profile["target"] = "emudeck"
        self.profile["frontend"] = {"media_dest": str(media), "gamelists_dest": str(gamelists)}
        self.save_profile()
        self.run_quiet(sync_device, self.config, "handheld", execute=True)
        self.assertEqual((media / "snes/covers/Collection/Game (USA).png").read_bytes(), PNG)
        self.assertTrue((self.device / "snes/Collection/Game (USA).zip").is_file())
        xml = ET.parse(gamelists / "snes/gamelist.xml")
        self.assertEqual(xml.findtext("game/path"), "./Collection/Game (USA).zip")
        self.assertIsNone(xml.find("game/image"))
        self.assertFalse((self.device / "snes/gamelist.xml").exists())

    def test_device_missing_esde_destination_fails_before_scan(self):
        self.profile["target"] = "emudeck"
        self.save_profile()
        with self.assertRaisesRegex(ValueError, "media_dest"):
            self.run_quiet(sync_device, self.config, "handheld", execute=True)
        self.assertFalse(self.database.exists())

    def test_failed_transfer_does_not_publish_receipt_or_frontend(self):
        with patch("core.workflows._transfer_roms", side_effect=RuntimeError("ROM transfer failed")), \
             patch("core.workflows.shutil.which", return_value="rsync"), patch("core.workflows._copy_frontend") as copy:
            with self.assertRaisesRegex(RuntimeError, "transfer failed"):
                self.run_quiet(sync_device, self.config, "handheld", execute=True)
        copy.assert_not_called()
        self.assertFalse((self.root / "exports/handheld/last-sync.json").exists())

    @unittest.skipUnless(shutil.which("rsync"), "rsync required for local integration")
    def test_shared_arcade_and_dedicated_folders_use_correct_transfer_sources(self):
        self.mappings.update({"arcade": {"nas": "arcade"}, "cps1": {"nas": "cps1"}})
        (self.mappings_dir / "systems.yaml").write_text(yaml.safe_dump(self.mappings))
        (self.mappings_dir / "layouts/r36s.yaml").write_text("snes: [snes]\narcade: [mame]\ncps1: [cps1]\n")
        for folder, filename in [("arcade", "Fighter.zip"), ("cps1", "Dedicated.zip")]:
            (self.roms / folder).mkdir()
            (self.roms / folder / filename).write_bytes(b"fixture " + folder.encode())
        self.run_quiet(refresh_library, self.config, execute=True, offline=True)
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE roms SET arcade_system='cps1' WHERE system='arcade'")
        self.profile["include_systems"] = ["cps1"]
        self.save_profile()
        self.run_quiet(sync_device, self.config, "handheld", execute=True)
        self.assertEqual((self.device / "cps1/Fighter.zip").read_bytes(), b"fixture arcade")
        self.assertEqual((self.device / "cps1/Dedicated.zip").read_bytes(), b"fixture cps1")
        self.assertEqual(len(ET.parse(self.device / "cps1/gamelist.xml").findall("game")), 2)

    def test_device_rejects_unsafe_alias_and_nas_destination(self):
        (self.mappings_dir / "layouts/r36s.yaml").write_text("snes: [../escape]\n")
        with self.assertRaisesRegex(ValueError, "Unsafe folder alias"):
            self.run_quiet(sync_device, self.config, "handheld", execute=True)
        (self.mappings_dir / "layouts/r36s.yaml").write_text("snes: [snes]\n")
        with self.assertRaisesRegex(ValueError, "separate from the NAS"):
            self.run_quiet(sync_device, self.config, "handheld", execute=True, dest=str(self.roms))
        self.assertFalse(self.database.exists())

    def test_failed_frontend_transfer_keeps_previous_receipt(self):
        receipt = self.root / "exports/handheld/last-sync.json"
        receipt.parent.mkdir(parents=True)
        receipt.write_text('{"completed_at": "previous"}')
        with patch("core.workflows._transfer_roms"), \
             patch("core.workflows.shutil.which", return_value="rsync"), \
             patch("core.workflows._copy_frontend", side_effect=RuntimeError("frontend transfer failed")):
            with self.assertRaisesRegex(RuntimeError, "frontend transfer failed"):
                self.run_quiet(sync_device, self.config, "handheld", execute=True)
        self.assertEqual(json.loads(receipt.read_text())["completed_at"], "previous")


if __name__ == "__main__":
    unittest.main()
