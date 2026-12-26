"""ScummVM export selects canonical launchers and their owned components."""

from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import yaml

from core.exporter import create_export_plan
from core.frontend_export import prepare_frontend
from core.inventory import run_inventory
from core.workflows import sync_device


PDF = b'%PDF-1.4\nfixture manual\n%%EOF\n'


class ScummvmExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.roms = self.base / 'roms'
        self.root = self.roms / 'scummvm'
        self.root.mkdir(parents=True)
        self.mapping = {'scummvm': {'nas': 'scummvm', 'folder_based': True, 'subfolder_exclude': True}}
        self.layouts = {'r36s': {'scummvm': ['scummvm']}}
        self.profile = {'target': 'r36s', 'include_systems': ['scummvm']}
        mappings = self.base / 'mappings'
        (mappings / 'layouts').mkdir(parents=True)
        (mappings / 'systems.yaml').write_text(yaml.safe_dump(self.mapping))
        (mappings / 'layouts/r36s.yaml').write_text('scummvm: [scummvm]\n')
        profiles = self.base / 'profiles'
        profiles.mkdir()
        self.device = self.base / 'device'
        self.device.mkdir()
        excluded = self.base / 'excluded.yaml'
        excluded.write_text('media: [pdf, png, xml]\n')
        self.config = {'_config_dir': str(self.base), 'paths': {
            'roms': str(self.roms), 'database': str(self.base / 'inventory.sqlite'),
            'mappings': str(mappings / 'systems.yaml'), 'profiles': str(profiles),
            'exports': str(self.base / 'exports'), 'reports': str(self.base / 'reports'),
            'recycle_bin': str(self.base / 'recycle')},
            'scan': {'excluded_extensions': str(excluded)}}

    def file(self, relative, data=b'fixture game data'):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def manifest(self, games):
        rows = []
        for launcher, folder in games:
            rows.append({'launcher': launcher, 'folder': folder, 'title': 'Game ' + launcher,
                         'sha256': hashlib.sha256((self.root / launcher).read_bytes()).hexdigest()})
        self.file('.curator-scummvm.json', json.dumps({'schema': 'scummvm-consolidation-v1', 'games': rows}).encode())

    def inventory(self):
        with redirect_stdout(io.StringIO()):
            run_inventory(self.config, ['scummvm'], self.mapping)

    def plan(self, infer_root=False):
        return create_export_plan(self.config['paths']['database'], 'fixture', self.profile,
                                  self.mapping, self.base / 'exports',
                                  roms_root=None if infer_root else self.roms, layouts=self.layouts)

    def selected(self, plan):
        return {item.source.relative_to(self.root).as_posix() for item in plan.items}

    def fixture(self):
        self.file('Primary/game.scummvm', b'scumm:monkey\n')
        self.file('Primary/data.001')
        self.file('Primary/deeper/data.002')
        self.file('Primary/unused.scummvm', b'unused\n')
        self.file('Duplicate/data.001')
        self.file('Duplicate/old.scummvm', b'monkey\n')
        self.file('Old.svm', b'Duplicate\n')
        self.file('launchers/Old.scummvm', b'-p /old/path scumm:monkey\n')
        self.manifest([('Primary/game.scummvm', 'Primary')])
        self.inventory()

    def test_manifest_excludes_duplicate_folders_and_unselected_hooks(self):
        self.fixture()
        plan = self.plan()
        self.assertEqual(self.selected(plan), {'Primary/game.scummvm', 'Primary/data.001', 'Primary/deeper/data.002'})
        self.assertEqual((plan.summaries['scummvm'].seen, plan.summaries['scummvm'].selected), (1, 1))
        self.assertEqual(plan.total_size, sum(item.source.stat().st_size for item in plan.items))
        self.assertTrue((self.root / 'Duplicate/data.001').exists())

    def test_root_launchers_without_manifest_include_their_owned_folder(self):
        self.file('Alias.svm', b'Game Folder\n')
        self.file('Game Folder/data.001')
        self.file('Game Folder/nested.scummvm', b'scumm:monkey\n')
        self.file('Unowned/data.001')
        self.inventory()
        plan = self.plan()
        self.assertEqual(self.selected(plan), {'Alias.svm', 'Game Folder/data.001'})
        self.assertEqual(plan.summaries['scummvm'].selected, 1)

    def test_command_launcher_directory_is_not_exported_as_a_game(self):
        self.file('launchers/Game.scummvm', b'-p /storage/roms/scummvm/Game scumm:monkey\n')
        self.file('launchers/Extra.scummvm', b'not selected\n')
        self.file('Game/data.001')
        self.manifest([('launchers/Game.scummvm', 'Game')])
        self.inventory()
        plan = self.plan()
        self.assertEqual(self.selected(plan), {'launchers/Game.scummvm', 'Game/data.001'})
        self.assertEqual(plan.summaries['scummvm'].seen, 1)

    def test_shared_payload_is_emitted_once_and_game_cap_applies_to_launchers(self):
        self.file('Game/one.scummvm', b'scumm:monkey\n')
        self.file('Game/two.scummvm', b'scumm:monkey\n')
        self.file('Game/data.001')
        self.manifest([('Game/one.scummvm', 'Game'), ('Game/two.scummvm', 'Game')])
        self.inventory()
        plan = self.plan()
        self.assertEqual(len(plan.items), 3)
        self.assertEqual(plan.summaries['scummvm'].selected, 2)
        self.assertEqual(plan.summaries['scummvm'].selected_size, plan.total_size)
        self.profile['max_games_per_system'] = 1
        plan = self.plan()
        self.assertEqual(self.selected(plan), {'Game/one.scummvm', 'Game/data.001'})
        self.assertEqual((plan.summaries['scummvm'].selected, plan.summaries['scummvm'].capped), (1, 1))

    def test_legacy_planning_can_infer_root_from_inventory_paths(self):
        self.fixture()
        self.assertEqual(self.selected(self.plan(infer_root=True)), self.selected(self.plan()))

    def test_modified_manifest_hook_is_refused(self):
        self.fixture()
        self.file('Primary/game.scummvm', b'changed:hook\n')
        with self.assertRaisesRegex(ValueError, 'manifest launcher changed'):
            self.plan()

    def test_uninventoried_selected_launcher_requires_refresh(self):
        self.fixture()
        self.file('Primary/new.scummvm', b'scumm:monkey\n')
        self.manifest([('Primary/new.scummvm', 'Primary')])
        with self.assertRaisesRegex(ValueError, 'launcher missing from inventory'):
            self.plan()

    def test_missing_payload_component_requires_refresh(self):
        self.fixture()
        (self.root / 'Primary/data.001').unlink()
        with self.assertRaisesRegex(ValueError, 'inventory component missing'):
            self.plan()

    def test_unresolved_root_launcher_is_not_exported_without_game_data(self):
        self.file('Unknown.svm', b'Unknown Game\n')
        self.inventory()
        with self.assertRaisesRegex(ValueError, 'unresolved ScummVM game folder'):
            self.plan()

    def test_other_folder_based_systems_keep_directory_export_behavior(self):
        dos = self.roms / 'dos'
        for name in ('First', 'Second'):
            (dos / name).mkdir(parents=True)
            (dos / name / 'game.exe').write_bytes(b'fixture executable')
            (dos / name / 'data.001').write_bytes(b'fixture data')
        mapping = {'dos': {'nas': 'dos', 'folder_based': True}}
        with redirect_stdout(io.StringIO()):
            run_inventory(self.config, ['dos'], mapping)
        plan = create_export_plan(self.config['paths']['database'], 'dos-fixture',
                                  {'target': 'r36s', 'include_systems': ['dos']},
                                  mapping, self.base / 'exports', roms_root=self.roms,
                                  layouts={'r36s': {'dos': ['dos']}})
        self.assertEqual(len(plan.items), 4)
        self.assertEqual(plan.summaries['dos'].selected, 2)

    def test_filtered_frontend_links_only_selected_launcher_and_manual(self):
        self.fixture()
        self.file('manuals/Custom booklet.pdf', PDF)
        self.file('gamelist.xml', b'<gameList><game><path>./Primary/game.scummvm</path><name>My game</name><manual>./manuals/Custom booklet.pdf</manual><favorite>true</favorite></game></gameList>')
        with redirect_stdout(io.StringIO()):
            bundle = prepare_frontend(self.config, self.mapping, self.plan(), self.base / 'staging')
        xml = ET.parse(bundle.roms / 'scummvm/gamelist.xml')
        self.assertEqual(bundle.games, 1)
        self.assertEqual(xml.findtext('game/path'), './Primary/game.scummvm')
        self.assertEqual(xml.findtext('game/favorite'), 'true')
        self.assertEqual((bundle.roms / 'scummvm' / xml.findtext('game/manual')).read_bytes(), PDF)

    def test_device_sync_transfers_selected_launcher_payload_and_media_together(self):
        self.fixture()
        self.file('manuals/Custom booklet.pdf', PDF)
        self.file('gamelist.xml', b'<gameList><game><path>./Primary/game.scummvm</path><manual>./manuals/Custom booklet.pdf</manual></game></gameList>')
        profile = dict(self.profile, rsync={'dest': str(self.device)})
        (Path(self.config['paths']['profiles']) / 'fixture.yaml').write_text(yaml.safe_dump(profile))
        original = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with redirect_stdout(io.StringIO()), patch('httpx.Client.send', side_effect=AssertionError('No provider calls')):
            self.assertTrue(sync_device(self.config, 'fixture', ['scummvm'], execute=True))
        self.assertEqual((self.device / 'scummvm/Primary/data.001').read_bytes(), b'fixture game data')
        self.assertTrue((self.device / 'scummvm/Primary/deeper/data.002').is_file())
        self.assertFalse((self.device / 'scummvm/Duplicate').exists())
        self.assertFalse((self.device / 'scummvm/Old.svm').exists())
        self.assertFalse((self.device / 'scummvm/Primary/unused.scummvm').exists())
        xml = ET.parse(self.device / 'scummvm/gamelist.xml')
        self.assertEqual([g.findtext('path') for g in xml.findall('game')], ['./Primary/game.scummvm'])
        self.assertTrue((self.device / 'scummvm' / xml.findtext('game/manual')).is_file())
        self.assertEqual(original, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()})


if __name__ == '__main__':
    unittest.main()
