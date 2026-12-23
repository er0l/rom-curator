"""NAS boundary checks use disposable trees and never scan ROM contents."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
import io

from core.mappings import load_system_mappings, load_layouts, validate_layouts, validate_system_mappings
from core.nas_layout import check_nas_layout, print_nas_layout_report


class NasLayoutTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def check(self, mappings, **kwargs):
        return check_nas_layout(self.root, mappings, **kwargs)

    def test_metadata_and_game_subfolders_are_not_systems(self):
        for folder in ("snes/images", "snes/manuals", "snes/Game", ".curator", "bios"):
            (self.root / folder).mkdir(parents=True)
        report = self.check({"snes": {"nas": "snes"}, "nes": {"nas": "nes"}},
                            exclude_system_folders=["bios"])
        self.assertEqual(report.issues, [])
        self.assertEqual(report.present, ["snes"])
        self.assertEqual(report.missing, ["nes"])
        self.assertEqual(set(report.ignored), {".curator", "bios"})

    def test_unknown_and_case_mismatched_roots_fail(self):
        (self.root / "SNES").mkdir()
        (self.root / "unknown").mkdir()
        messages = [i.message for i in self.check({"snes": {"nas": "snes"}}).issues]
        self.assertTrue(any("Case mismatch" in m for m in messages))
        self.assertIn("Unmapped NAS folder: 'unknown'", messages)

    def test_nested_mapping_and_game_folders(self):
        (self.root / "arcade/mame2003-plus").mkdir(parents=True)
        (self.root / "arcade/game-data").mkdir()
        mappings = {"arcade": {"nas": "arcade"}, "mame2003-plus": {"nas": "arcade/mame2003-plus"}}
        report = self.check(mappings)
        self.assertEqual(report.issues, [])
        self.assertEqual(report.present, ["arcade", "arcade/mame2003-plus"])

    def test_namespace_containers_check_unknown_children(self):
        (self.root / "consoles/snes").mkdir(parents=True)
        (self.root / "consoles/unknown").mkdir()
        report = self.check({"snes": {"nas": "consoles/snes"}})
        self.assertEqual([i.message for i in report.issues], ["Unmapped NAS folder: 'consoles/unknown'"])

    def test_missing_is_optional_unless_required(self):
        (self.root / "snes").mkdir()
        mappings = {"snes": {"nas": "snes"}, "nes": {"nas": "nes"}}
        self.assertEqual(self.check(mappings).issues, [])
        self.assertTrue(any("unavailable: 'nes'" in i.message for i in self.check(mappings, require_present=True).issues))

    def test_target_names_routing_unmapped_and_support_are_distinct(self):
        mappings = {key: {'nas': key} for key in ('snes', 'lynx', 'switch', 'bios', 'nes')}
        for folder in ('snes', 'lynx', 'switch', 'bios'):
            (self.root / folder).mkdir()
        report = self.check(mappings, target='unofficialos', layout={'snes': ['snes'], 'lynx': ['atarilynx']})
        self.assertEqual(report.issues, [])
        self.assertEqual(report.target_routes, {'lynx': 'atarilynx', 'snes': 'snes'})
        self.assertEqual(report.no_target_mapping, ['switch'])
        self.assertEqual(report.support, ['bios'])
        output = io.StringIO()
        with redirect_stdout(output):
            print_nas_layout_report(report, [])
        self.assertIn('1 match; 1 routed; 1 without a verified export mapping; 1 support', output.getvalue())
        self.assertIn('ROUTE  lynx -> atarilynx', output.getvalue())
        self.assertIn('SUPPORT  bios', output.getvalue())

    def test_repository_layout_routes_and_shared_destinations(self):
        repo = Path(__file__).resolve().parents[1]
        mappings = load_system_mappings(repo / 'mappings/systems.yaml')
        layouts = load_layouts(repo / 'mappings/layouts')
        expected = {
            'batocera': {'amiga500': 'amiga500', 'jaguar': 'jaguar', 'lynx': 'lynx',
                         'megacd': 'megacd', 'plus4': 'cplus4', 'amstradgx4000': 'gx4000',
                         'msx': 'msx1', 'pico8': 'pico8', 'cps1': 'fbneo', 'cps2': 'fbneo',
                         'arcade': 'mame', 'mame2003-plus': 'mame'},
            'unofficialos': {'amiga500': 'amiga', 'amiga1200': 'amiga', 'jaguar': 'atarijaguar',
                             'lynx': 'atarilynx', 'megacd': 'megacd', 'msx': 'msx', 'pico8': 'pico-8',
                             'dos': 'pc', 'neogeocd': 'neocd', 'supergrafx': 'sgfx', 'scummvm': 'games'},
        }
        for target, routes in expected.items():
            for key, alias in routes.items():
                self.assertEqual(layouts[target][key][0], alias, (target, key))
            self.assertNotIn('bios', layouts[target])
            self.assertNotIn('switch', layouts[target])
        self.assertEqual(mappings['msx']['nas'], 'msx1')
        self.assertEqual(mappings['pico8']['nas'], 'pico8')
        shared = [i for i in validate_layouts(layouts, mappings) if 'shared destination' in i.message]
        self.assertTrue(shared)
        self.assertTrue(all(i.level == 'info' for i in shared))

    def test_target_option_requires_check_and_known_layout(self):
        repo = Path(__file__).resolve().parents[1]
        command = [sys.executable, str(repo / 'romcurator.py'), 'mappings']
        result = subprocess.run(command + ['--target', 'unofficialos'], cwd=repo, text=True, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('--target requires --check-nas', result.stdout + result.stderr)
        result = subprocess.run(command + ['--check-nas', '--target', 'nonexistent'], cwd=repo, text=True, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn('Unknown target layout', result.stdout + result.stderr)

    def test_missing_root_and_empty_root_fail(self):
        mappings = {"snes": {"nas": "snes"}}
        self.assertTrue(self.check(mappings).issues)
        report = check_nas_layout(self.root / "not-mounted", mappings)
        self.assertTrue(any("NAS mount" in i.message for i in report.issues))

    def test_symlink_is_not_followed(self):
        (self.root / "actual").mkdir()
        (self.root / "snes").symlink_to(self.root / "actual", target_is_directory=True)
        report = self.check({"snes": {"nas": "snes"}})
        self.assertEqual(report.present, [])
        self.assertTrue(any("symlink" in i.message for i in report.issues))

    def test_file_blocks_mapped_directory(self):
        (self.root / "snes").write_text("fixture")
        report = self.check({"snes": {"nas": "snes"}})
        self.assertTrue(any("non-directory" in i.message for i in report.issues))

    def test_duplicate_case_and_exclusion_conflicts_fail(self):
        mappings = {"one": {"nas": "snes"}, "two": {"nas": "snes"}, "three": {"nas": "SNES"}}
        (self.root / "snes").mkdir()
        messages = [i.message for i in self.check(mappings, exclude_system_folders=["snes"]).issues]
        for expected in ("maps to both", "differ only by case", "conflicts with ignored"):
            self.assertTrue(any(expected in message for message in messages))

    def test_unsafe_and_non_string_paths_are_rejected(self):
        for nas in ("/snes", "../snes", "arcade/../snes", "a//b", "a/", ".", "a\\b", ["snes"]):
            with self.subTest(nas=nas):
                issues = validate_system_mappings({"snes": {"nas": nas}})
                self.assertTrue(any(i.level == "error" for i in issues))

    def test_documented_folder_catalog_matches_mapping_source(self):
        repo = Path(__file__).resolve().parents[1]
        mappings = load_system_mappings(repo / "mappings/systems.yaml")
        document = (repo / "docs/NAS_LAYOUT.md").read_text()
        catalog = [line for line in document.splitlines() if line.startswith("| `")]
        self.assertEqual(catalog, [f"| `{key}` | `{row['nas']}/` |" for key, row in sorted(mappings.items())])

    def test_cli_failure_exit_and_read_only_behavior(self):
        repo = Path(__file__).resolve().parents[1]
        (self.root / "snes").mkdir()
        command = [sys.executable, str(repo / "romcurator.py"), "--roms", str(self.root), "mappings", "--check-nas"]
        before = sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*"))
        result = subprocess.run(command, cwd=repo, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Mapped folders present: 1", result.stdout)
        self.assertEqual(before, sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*")))
        (self.root / "unknown").mkdir()
        result = subprocess.run(command, cwd=repo, text=True, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("Unmapped NAS folder: 'unknown'", result.stdout)


if __name__ == "__main__":
    unittest.main()
