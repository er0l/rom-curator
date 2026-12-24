"""Incoming bootstrap imports use payload identity and preserve both libraries."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import struct
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

import yaml

from core.device_reconcile import apply_plan, plan_gba, rom_digest, run_reconciliation
from romcurator import main

PNG = b'\x89PNG\r\n\x1a\n' + b'fixture png bytes' * 3
PDF = b'%PDF-1.4\n' + b'fixture manual bytes' * 3


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.nas = self.root / 'nas/gba'
        self.card = self.root / 'card/gba'
        self.nas.mkdir(parents=True)
        self.card.mkdir(parents=True)
        self.name = 'Game (USA).zip'
        for folder, compression in [(self.nas, zipfile.ZIP_STORED), (self.card, zipfile.ZIP_DEFLATED)]:
            with zipfile.ZipFile(folder / self.name, 'w', compression=compression) as archive:
                archive.writestr('Game.gba', b'identical ROM payload' * 100)
        self.nas_xml = '<gameList><game custom="keep"><path>./Game (USA).zip</path><name>My title</name><publisher>My publisher</publisher><favorite>true</favorite><playcount>4</playcount></game></gameList>'
        self.card_xml = '<gameList><game><path>./Game (USA).zip</path><name>Provider title</name><desc>Device description</desc><publisher>Other publisher</publisher><manual>./manuals/Game-manual.pdf</manual><playcount>8</playcount></game></gameList>'
        (self.nas / 'gamelist.xml').write_text(self.nas_xml)
        (self.card / 'gamelist.xml').write_text(self.card_xml)
        (self.card / 'manuals').mkdir()
        (self.card / 'manuals/Game-manual.pdf').write_bytes(PDF)
        mappings = self.root / 'mappings'
        (mappings / 'layouts').mkdir(parents=True)
        (mappings / 'systems.yaml').write_text('gba: {nas: gba}\n')
        (mappings / 'layouts/unofficialos.yaml').write_text('gba: [gba]\n')
        profiles = self.root / 'profiles'
        profiles.mkdir()
        (profiles / 'handheld.yaml').write_text('name: handheld\ntarget: unofficialos\ninclude_systems: [gba]\n')
        self.config = {'_config_dir': str(self.root), 'paths': {'roms': str(self.nas.parent),
                       'database': str(self.root / 'index.sqlite'), 'reports': str(self.root / 'reports'),
                       'payload_hash_cache': str(self.root / 'cache/payloads.sqlite'),
                       'mappings': str(mappings / 'systems.yaml'), 'profiles': str(profiles)}}

    def plan(self):
        return plan_gba(self.nas, self.card.parent, ['gba'], progress=lambda *a, **kw: None)

    def snapshot(self, path):
        return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob('*') if p.is_file()}

    def test_repacked_payload_identity_and_preview_without_writes(self):
        before = self.snapshot(self.root)
        plan, _, _ = self.plan()
        self.assertNotEqual((self.nas / self.name).stat().st_size, (self.card / self.name).stat().st_size)
        self.assertEqual(plan['counts']['matched'], 1)
        self.assertEqual(plan['counts']['fills'], 1)
        self.assertEqual(plan['counts']['media'], 1)
        self.assertEqual(self.snapshot(self.root), before)

    def test_import_preserves_conflicts_device_and_personal_fields_and_is_idempotent(self):
        device_before = self.snapshot(self.card)
        plan, original, staged = self.plan()
        self.assertTrue(apply_plan(plan, original, staged))
        game = ET.parse(self.nas / 'gamelist.xml').find('game')
        self.assertEqual(game.findtext('desc'), 'Device description')
        self.assertEqual(game.findtext('publisher'), 'My publisher')
        self.assertEqual(game.findtext('name'), 'My title')
        self.assertEqual(game.findtext('playcount'), '4')
        self.assertEqual(game.findtext('favorite'), 'true')
        self.assertEqual(game.attrib, {'custom': 'keep'})
        self.assertEqual((self.nas / game.findtext('manual')).read_bytes(), PDF)
        self.assertEqual(self.snapshot(self.card), device_before)
        self.assertEqual(len(list((self.nas / '.curator-backups').glob('*.xml'))), 1)
        second, original, staged = self.plan()
        self.assertEqual(second['counts']['fills'], 0)
        self.assertEqual(second['counts']['media'], 0)
        self.assertFalse(apply_plan(second, original, staged))

    def test_different_rom_prevents_metadata_import(self):
        with zipfile.ZipFile(self.card / self.name, 'w') as archive:
            archive.writestr('Game.gba', b'different revision')
        plan, _, _ = self.plan()
        self.assertEqual(plan['counts']['matched'], 0)
        self.assertEqual(plan['counts']['fills'], 0)
        self.assertEqual(plan['conflicts'][0]['field'], 'ROM')

    def renamed_nas_rom(self):
        name = 'Different NAS name.zip'
        (self.nas / self.name).rename(self.nas / name)
        root = ET.fromstring(self.nas_xml)
        root.find('game/path').text = './' + name
        ET.ElementTree(root).write(self.nas / 'gamelist.xml')
        return name

    def test_reviewed_association_verifies_payload_and_preserves_nas_path(self):
        name = self.renamed_nas_rom()
        self.assertEqual(self.plan()[0]['counts']['matched'], 0)
        before = self.snapshot(self.root)
        plan, original, staged = plan_gba(self.nas, self.card.parent, ['gba'],
                                         associations={self.name: name}, progress=lambda *a, **kw: None)
        self.assertEqual(self.snapshot(self.root), before)
        self.assertEqual(plan['counts']['matched'], 1)
        self.assertEqual(plan['matched'][0]['association'], 'profile')
        self.assertEqual(staged.findtext('game/path'), './' + name)
        self.assertEqual(staged.findtext('game/name'), 'My title')
        self.assertTrue(apply_plan(plan, original, staged))
        again, _, _ = plan_gba(self.nas, self.card.parent, ['gba'],
                               associations={self.name: name}, progress=lambda *a, **kw: None)
        self.assertEqual(again['counts']['fills'], 0)
        self.assertEqual(again['counts']['media'], 0)

    def test_reviewed_association_cannot_bypass_payload_mismatch(self):
        name = self.renamed_nas_rom()
        with zipfile.ZipFile(self.nas / name, 'w') as archive:
            archive.writestr('Different.gba', b'different game data')
        plan, _, _ = plan_gba(self.nas, self.card.parent, ['gba'],
                              associations={self.name: name}, progress=lambda *a, **kw: None)
        self.assertEqual(plan['counts']['matched'], 0)
        self.assertEqual(plan['counts']['fills'], 0)
        self.assertEqual(plan['conflicts'][0]['field'], 'ROM')

    def test_reviewed_association_ownership_collisions_are_excluded(self):
        (self.card / 'Another.gba').write_bytes(b'identical ROM payload' * 100)
        root = ET.fromstring(self.card_xml)
        game = ET.SubElement(root, 'game')
        ET.SubElement(game, 'path').text = './Another.gba'
        ET.ElementTree(root).write(self.card / 'gamelist.xml')
        plan, _, _ = plan_gba(self.nas, self.card.parent, ['gba'],
                              associations={'Another.gba': self.name}, progress=lambda *a, **kw: None)
        self.assertEqual(plan['counts']['matched'], 0)
        self.assertEqual(plan['counts']['unmatched'], 2)

    def test_association_validation_and_inactive_entries(self):
        invalid = ([self.name], {self.name: '../escape.zip'}, {'../escape.zip': self.name},
                   {self.name: 'missing.zip'}, {self.name: 2},
                   {self.name: self.name, './' + self.name: self.name})
        for mapping in invalid:
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                plan_gba(self.nas, self.card.parent, ['gba'], associations=mapping,
                         progress=lambda *a, **kw: None)
        plan, _, _ = plan_gba(self.nas, self.card.parent, ['gba'],
                              associations={'Not on this card.zip': 'Old name.zip'},
                              progress=lambda *a, **kw: None)
        self.assertEqual(plan['inactive_associations'], ['Not on this card.zip'])
        self.assertEqual(plan['counts']['matched'], 1)

    def test_workflow_loads_reviewed_profile_associations(self):
        name = self.renamed_nas_rom()
        path = Path(self.config['paths']['profiles']) / 'handheld.yaml'
        profile = yaml.safe_load(path.read_text())
        profile['reconciliation'] = {'associations': {'gba': {self.name: name}},
                                     'skip_fields': {'gba': {self.name: ['desc']}}}
        path.write_text(yaml.safe_dump(profile))
        report = self.root / 'association-report.json'
        with redirect_stdout(io.StringIO()):
            run_reconciliation(self.config, 'handheld', ['gba'], dest=str(self.card.parent), report=str(report))
        result = json.loads(report.read_text())
        self.assertEqual(result['counts']['matched'], 1)
        self.assertEqual(result['matched'][0]['nas_game'], name)
        self.assertEqual(result['counts']['fills'], 0)
        self.assertEqual(result['skipped_fields'][0]['field'], 'desc')

    def test_reviewed_field_exclusions_preserve_nas_values_and_report_source(self):
        plan, _, staged = plan_gba(self.nas, self.card.parent, ['gba'],
                                   skip_fields={self.name: ['desc', 'publisher']},
                                   progress=lambda *a, **kw: None)
        self.assertEqual(plan['counts']['fills'], 0)
        self.assertIsNone(staged.find('game/desc'))
        self.assertEqual(staged.findtext('game/publisher'), 'My publisher')
        self.assertEqual(plan['counts']['skipped_fields'], 2)
        self.assertFalse(any(x['field'] == 'publisher' for x in plan['conflicts']))
        for mapping in ([self.name], {self.name: 'desc'}, {self.name: ['video']},
                        {'../escape.zip': ['desc']}, {self.name: [3]}):
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                plan_gba(self.nas, self.card.parent, ['gba'], skip_fields=mapping,
                         progress=lambda *a, **kw: None)

    def test_formatting_differences_are_reported_separately_without_xml_changes(self):
        nas = ET.fromstring(self.nas_xml)
        device = ET.fromstring(self.card_xml)
        for root, rating, desc in ((nas, '0.00', 'Same text\nwith whitespace'),
                                   (device, '0', 'Same text with   whitespace')):
            game = root.find('game')
            ET.SubElement(game, 'rating').text = rating
            existing = game.find('desc')
            if existing is None:
                existing = ET.SubElement(game, 'desc')
            existing.text = desc
        ET.ElementTree(nas).write(self.nas / 'gamelist.xml')
        ET.ElementTree(device).write(self.card / 'gamelist.xml')
        before = self.snapshot(self.root)
        plan, _, staged = self.plan()
        self.assertEqual(plan['counts']['formatting_equivalent'], 2)
        self.assertFalse(any(x['field'] in ('rating', 'desc') for x in plan['conflicts']))
        self.assertEqual(staged.findtext('game/rating'), '0.00')
        self.assertEqual(staged.findtext('game/desc'), 'Same text\nwith whitespace')
        self.assertEqual(self.snapshot(self.root), before)

    def test_substantive_metadata_differences_remain_conflicts(self):
        from core.device_reconcile import equivalent_text
        self.assertFalse(equivalent_text('rating', '0.7', '0.8'))
        self.assertFalse(equivalent_text('rating', 'NaN', 'NaN'))
        self.assertFalse(equivalent_text('name', 'Game USA', 'Game Europe'))
        self.assertFalse(equivalent_text('releasedate', '20030101T000000', '20031002T000000'))

    def test_corrupt_deflate_on_either_side_is_reported_and_other_games_continue(self):
        for corrupt_folder in (self.nas, self.card):
            with self.subTest(side=corrupt_folder.name):
                # Restore the pair, then damage the actual compressed stream.
                for folder in (self.nas, self.card):
                    with zipfile.ZipFile(folder / self.name, 'w', zipfile.ZIP_DEFLATED) as archive:
                        archive.writestr('Game.gba', b'identical ROM payload' * 100)
                    (folder / 'Healthy.gba').write_bytes(b'healthy payload')
                broken = corrupt_folder / self.name
                data = bytearray(broken.read_bytes())
                name_size, extra_size = struct.unpack_from('<HH', data, 26)
                data[30 + name_size + extra_size] = 7  # Invalid DEFLATE block type.
                broken.write_bytes(data)
                with self.assertRaises(ValueError) as error:
                    rom_digest(broken)
                self.assertIn(str(broken), str(error.exception))
                for folder, text in ((self.nas, self.nas_xml), (self.card, self.card_xml)):
                    root = ET.fromstring(text)
                    game = ET.SubElement(root, 'game')
                    ET.SubElement(game, 'path').text = './Healthy.gba'
                    if folder == self.card:
                        ET.SubElement(game, 'desc').text = 'Healthy description'
                    ET.ElementTree(root).write(folder / 'gamelist.xml')
                before = self.snapshot(self.root)
                messages = []
                plan, original, staged = plan_gba(self.nas, self.card.parent, ['gba'],
                                                 progress=lambda message, **kw: messages.append(message))
                self.assertEqual(self.snapshot(self.root), before)
                self.assertEqual(plan['counts']['matched'], 1)
                self.assertEqual(plan['counts']['fills'], 1)
                self.assertEqual(plan['counts']['media'], 0)
                self.assertEqual(plan['counts']['errors'], 1)
                self.assertEqual(plan['errors'][0]['field'], 'ROM')
                self.assertIn(str(broken), plan['errors'][0]['reason'])
                self.assertTrue(any('Skipping ROM verification' in m for m in messages))
                self.assertIsNone(staged.findall('game')[0].find('desc'))
                self.assertTrue(apply_plan(plan, original, staged))
                self.assertEqual(ET.parse(self.nas / 'gamelist.xml').findall('game')[1].findtext('desc'),
                                 'Healthy description')

    def test_duplicate_nas_entries_are_preserved_and_excluded(self):
        root = ET.fromstring(self.nas_xml)
        root.append(deepcopy(root.find('game')))
        ET.ElementTree(root).write(self.nas / 'gamelist.xml')
        plan, original, staged = self.plan()
        self.assertEqual(plan['counts']['matched'], 0)
        self.assertEqual(plan['counts']['fills'], 0)
        self.assertEqual(plan['conflicts'][0]['field'], 'NAS XML')
        self.assertEqual(len(staged.findall('game')), 2)

    def test_rom_mutation_rejected_before_import(self):
        plan, original, staged = self.plan()
        (self.card / self.name).write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'ROM changed'):
            apply_plan(plan, original, staged)
        self.assertEqual((self.nas / 'gamelist.xml').read_text(), self.nas_xml)
        self.assertFalse((self.nas / 'manuals').exists())

    def test_concurrent_xml_change_is_preserved(self):
        plan, original, staged = self.plan()
        (self.nas / 'gamelist.xml').write_text('<gameList/>')
        with self.assertRaisesRegex(ValueError, 'Gamelist changed'):
            apply_plan(plan, original, staged)
        self.assertEqual((self.nas / 'gamelist.xml').read_text(), '<gameList/>')

    def test_changed_source_media_is_rejected_before_xml_or_copy(self):
        plan, original, staged = self.plan()
        (self.card / 'manuals/Game-manual.pdf').write_bytes(PDF + b'changed')
        with self.assertRaisesRegex(ValueError, 'Source media changed'):
            apply_plan(plan, original, staged)
        self.assertEqual((self.nas / 'gamelist.xml').read_text(), self.nas_xml)
        self.assertFalse((self.nas / 'manuals').exists())

    def test_existing_media_is_retained_without_claiming_equal_content(self):
        (self.nas / 'manuals').mkdir()
        (self.nas / 'manuals/existing.pdf').write_bytes(PDF)
        (self.nas / 'gamelist.xml').write_text(self.nas_xml.replace('</game>', '<manual>./manuals/existing.pdf</manual></game>'))
        plan, _, _ = self.plan()
        self.assertEqual(plan['counts']['media'], 0)
        self.assertEqual(plan['retained_media'][0]['content_comparison'], 'deferred')

    def test_device_absolute_paths(self):
        (self.card / 'gamelist.xml').write_text(self.card_xml.replace('./Game (USA).zip', '/storage/roms/gba/Game (USA).zip'))
        self.assertEqual(self.plan()[0]['counts']['matched'], 1)

    def test_symlink_and_escape_media_are_refused(self):
        for replacement in ['../outside.pdf', './manuals/link.pdf']:
            with self.subTest(replacement=replacement):
                link = self.card / 'manuals/link.pdf'
                if not link.exists():
                    link.symlink_to(self.card / 'manuals/Game-manual.pdf')
                (self.card / 'gamelist.xml').write_text(self.card_xml.replace('./manuals/Game-manual.pdf', replacement))
                with self.assertRaises(ValueError):
                    self.plan()

    def test_raw_rom_matches_repacked_zip(self):
        raw = self.card / 'Game (USA).gba'
        raw.write_bytes(b'identical ROM payload' * 100)
        (self.card / 'gamelist.xml').write_text(self.card_xml.replace(self.name, raw.name))
        self.assertEqual(self.plan()[0]['counts']['matched'], 1)

    def test_multiple_device_entries_cannot_claim_one_nas_rom(self):
        raw = self.card / 'Game (USA).gba'
        raw.write_bytes(b'identical ROM payload' * 100)
        root = ET.fromstring(self.card_xml)
        duplicate = deepcopy(root.find('game'))
        duplicate.find('path').text = './' + raw.name
        root.append(duplicate)
        ET.ElementTree(root).write(self.card / 'gamelist.xml')
        plan, _, _ = self.plan()
        self.assertEqual(plan['counts']['matched'], 0)
        self.assertEqual(plan['counts']['fills'], 0)

    def test_existing_destination_is_never_clobbered(self):
        plan, original, staged = self.plan()
        destination = self.nas / plan['media'][0]['path']
        destination.parent.mkdir()
        destination.write_bytes(b'concurrent file')
        with self.assertRaises(FileExistsError):
            apply_plan(plan, original, staged)
        self.assertEqual(destination.read_bytes(), b'concurrent file')
        self.assertEqual((self.nas / 'gamelist.xml').read_text(), self.nas_xml)

    def test_missing_rom_has_no_deletion_action(self):
        (self.card / self.name).unlink()
        plan, _, _ = self.plan()
        self.assertIn('no deletion inferred', plan['unmatched'][0]['reason'])
        self.assertEqual(plan['counts']['fills'], 0)

    def test_existing_local_unlinked_media_takes_priority(self):
        (self.nas / 'manuals').mkdir()
        (self.nas / 'manuals/Game (USA)-manual.pdf').write_bytes(PDF + b'NAS version')
        plan, _, _ = self.plan()
        self.assertEqual(plan['media'][0]['action'], 'link-existing')

    def test_invalid_provider_fields_are_reported_not_written(self):
        (self.card / 'gamelist.xml').write_text(self.card_xml.replace('</game>', '<releasedate>261780101T000000</releasedate><rating>90</rating></game>'))
        plan, _, staged = self.plan()
        self.assertEqual(plan['counts']['errors'], 2)
        self.assertIsNone(staged.find('game/releasedate'))
        self.assertIsNone(staged.find('game/rating'))

    def test_workflow_report_and_scope_guard(self):
        report = self.root / 'review.json'
        with redirect_stdout(io.StringIO()):
            self.assertTrue(run_reconciliation(self.config, 'handheld', ['gba'], dest=str(self.card.parent), report=str(report)))
        self.assertEqual(json.loads(report.read_text())['status'], 'preview')
        self.assertFalse((self.root / 'index.sqlite').exists())
        with self.assertRaisesRegex(ValueError, 'Report already exists'):
            run_reconciliation(self.config, 'handheld', ['gba'], dest=str(self.card.parent), execute=True, report=str(report))
        self.assertEqual((self.nas / 'gamelist.xml').read_text(), self.nas_xml)
        with self.assertRaisesRegex(ValueError, 'included and not excluded'):
            run_reconciliation(self.config, 'handheld', ['snes'], dest=str(self.card.parent))

    def test_cli_reconciliation_dispatch_and_preview(self):
        configuration = self.root / 'config.yaml'
        configuration.write_text(yaml.safe_dump(self.config))
        report = self.root / 'cli-review.json'
        before = self.snapshot(self.nas)
        with redirect_stdout(io.StringIO()):
            result = main(['--config', str(configuration), 'device', 'sync', 'handheld',
                           '--systems', 'gba', '--dest', str(self.card.parent), '--reconcile',
                           '--reconcile-report', str(report)])
        self.assertEqual(result, 0)
        self.assertEqual(self.snapshot(self.nas), before)
        self.assertEqual(json.loads(report.read_text())['status'], 'preview')

    def test_persistent_cache_reuses_preview_for_execution_and_rehash_bypasses(self):
        with redirect_stdout(io.StringIO()):
            run_reconciliation(self.config, 'handheld', ['gba'], dest=str(self.card.parent))
            with patch('core.device_reconcile.rom_digest', side_effect=AssertionError('Should reuse hashes')):
                run_reconciliation(self.config, 'handheld', ['gba'], dest=str(self.card.parent), execute=True)
            with patch('core.device_reconcile.rom_digest', wraps=rom_digest) as hashing:
                run_reconciliation(self.config, 'handheld', ['gba'], dest=str(self.card.parent), rehash=True)
                self.assertEqual(hashing.call_count, 2)
        self.assertTrue(Path(self.config['paths']['payload_hash_cache']).is_file())

    def test_no_cache_preview_and_cli_rehash(self):
        with redirect_stdout(io.StringIO()):
            run_reconciliation(self.config, 'handheld', ['gba'], dest=str(self.card.parent), no_hash_cache=True)
        self.assertFalse(Path(self.config['paths']['payload_hash_cache']).exists())
        configuration = self.root / 'cache-config.yaml'
        configuration.write_text(yaml.safe_dump(self.config))
        with redirect_stdout(io.StringIO()), patch('core.device_reconcile.rom_digest', wraps=rom_digest) as hashing:
            self.assertEqual(main(['--config', str(configuration), 'device', 'sync', 'handheld',
                                   '--systems', 'gba', '--dest', str(self.card.parent), '--reconcile', '--rehash']), 0)
            self.assertEqual(hashing.call_count, 2)

    def test_menu_import_previews_and_requires_execute_confirmation(self):
        from core.menu import run_menu
        class Terminal(io.StringIO):
            def isatty(self):
                return True
        with patch('sys.stdin.isatty', return_value=True), redirect_stdout(Terminal()), \
             patch('core.menu.show_status', return_value=True), \
             patch('builtins.input', side_effect=['4', 'handheld', '2', 'gba', str(self.card.parent), 'execute', '0']), \
             patch('core.device_reconcile.run_reconciliation', return_value=True) as reconcile, \
             patch('core.menu.sync_device') as outgoing:
            self.assertEqual(run_menu(self.config), 0)
        self.assertEqual([call.kwargs['execute'] for call in reconcile.call_args_list], [False, True])
        self.assertEqual(reconcile.call_args.kwargs['systems'], ['gba'])
        outgoing.assert_not_called()
