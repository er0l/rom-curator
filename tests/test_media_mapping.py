"""Verify media rescue across raw/ZIP ROM names without risking original assets."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

from core.media_mapping import map_media
from romcurator import main


PNG = b'\x89PNG\r\n\x1a\n' + b'fixture image bytes'
VIDEO = b'\0\0\0\x18ftypisom' + b'fixture video bytes'
PDF = b'%PDF-1.4 fixture manual'


class MediaMappingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source, self.target = self.root / 'card', self.root / 'master'
        self.source.mkdir()
        self.target.mkdir()
        self.raw = 'Old Title (UE) [!].gb'
        self.zipped = 'Different Title (USA).zip'
        self.payload = b'nonzero cartridge bytes' * 10
        self.put(self.source, self.raw, self.payload)
        self.archive(self.target, self.zipped, self.payload)

    def put(self, root, name, data):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def archive(self, root, name, data, member='internal-name.gb'):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(member, data)
        return path

    def media(self, name='images/Old Title (UE) [!]-image.png', data=PNG, copied=True):
        self.put(self.source, name, data)
        if copied:
            self.put(self.target, name, data)
        return name

    def run_map(self, **options):
        return map_media(self.source, self.target, system='gb', extensions={'gb'},
                         progress=lambda _: None, **options)

    def snapshot(self, root):
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}

    def test_preview_maps_verified_payloads_across_names_and_keeps_originals(self):
        image = self.media()
        self.media('videos/Old Title (UE) [!]-video.mp4', VIDEO)
        self.media('manuals/Old Title (UE) [!]-manual.pdf', PDF)
        self.put(self.source, 'gamelist.xml', f'<gameList><game><path>./{self.raw}</path><image>./{image}</image></game></gameList>'.encode())
        before = self.snapshot(self.root)
        report = self.run_map(detail=True, report_path=self.root / 'preview.json')
        self.assertEqual(report['counts'], {'copy': 3})
        self.assertEqual(report['verified_rom_associations'], {self.raw: self.zipped})
        self.assertEqual(report['remaining_target_orphan_candidates'], [])
        self.assertEqual(report['copied'], [])
        self.assertEqual({p: data for p, data in self.snapshot(self.root).items() if p != 'preview.json'}, before)
        saved = json.loads((self.root / 'preview.json').read_text())
        self.assertEqual(saved['status'], 'preview')

    def test_execute_creates_canonical_copies_and_repeat_does_not_overwrite(self):
        original = self.media()
        self.media('videos/Old Title (UE) [!]-video.mp4', VIDEO)
        self.media('manuals/Old Title (UE) [!]-manual.pdf', PDF)
        before = self.snapshot(self.source)
        report = self.run_map(execute=True)
        self.assertEqual(len(report['copied']), 3)
        self.assertEqual((self.target / 'images/Different Title (USA)-image.png').read_bytes(), PNG)
        self.assertEqual((self.target / 'videos/Different Title (USA)-video.mp4').read_bytes(), VIDEO)
        self.assertEqual((self.target / 'manuals/Different Title (USA)-manual.pdf').read_bytes(), PDF)
        self.assertEqual((self.target / original).read_bytes(), PNG)
        self.assertEqual(self.snapshot(self.source), before)
        self.assertFalse((self.target / 'gamelist.xml').exists())
        self.assertEqual(self.run_map(execute=True)['copied'], [])

    def test_mapper_can_import_media_not_yet_copied_to_nas(self):
        self.media(copied=False)
        report = self.run_map(execute=True)
        self.assertEqual(report['copied'], ['images/Different Title (USA)-image.png'])
        self.assertEqual(report['media'][0]['origin'], 'source')

    def test_explicit_xml_maps_custom_media_names_and_preserves_xml_bytes(self):
        art = self.media('custom/special.png')
        self.put(self.source, 'gamelist.xml', f'<gameList><game><path>./{self.raw}</path><thumbnail>./{art}</thumbnail><favorite>true</favorite></game></gameList>'.encode())
        before = (self.source / 'gamelist.xml').read_bytes()
        report = self.run_map(execute=True)
        self.assertEqual(report['copied'], ['images/Different Title (USA)-thumb.png'])
        self.assertEqual((self.source / 'gamelist.xml').read_bytes(), before)
        self.assertNotIn('favorite', json.dumps(report))

    def test_unique_titles_without_identical_payloads_are_review_only(self):
        self.archive(self.target, self.zipped, b'a different dump')
        self.media()
        before = self.snapshot(self.target)
        report = self.run_map(execute=True)
        self.assertEqual(report['copied'], [])
        self.assertEqual(report['counts']['review'], 1)
        self.assertIn('No verified identical', report['media'][0]['reason'])
        self.assertEqual(self.snapshot(self.target), before)

    def test_identical_target_variants_are_ambiguous(self):
        self.archive(self.target, 'Second Name (Europe).zip', self.payload)
        self.media()
        report = self.run_map(execute=True)
        self.assertEqual(report['copied'], [])
        self.assertEqual(len(report['media'][0]['target_candidates']), 2)
        self.assertIn('Multiple target ROMs', report['media'][0]['reason'])

    def test_conflicting_existing_target_files_are_never_overwritten(self):
        self.media()
        existing = self.put(self.target, 'images/Different Title (USA)-image.png', b'original NAS artwork')
        report = self.run_map(execute=True)
        self.assertEqual(report['copied'], [])
        self.assertEqual(report['counts']['review'], 1)
        self.assertEqual(existing.read_bytes(), b'original NAS artwork')

    def test_different_already_copied_original_is_retained_for_review(self):
        original = self.media()
        self.put(self.target, original, b'NAS original differs')
        report = self.run_map(execute=True)
        self.assertEqual(report['copied'], [])
        self.assertIn('differs from source', report['media'][0]['reason'])

    def test_competing_assets_are_not_chosen_by_iteration_order(self):
        self.media('images/one.png', PNG)
        self.media('images/two.png', PNG + b'different')
        self.put(self.source, 'gamelist.xml', f'<gameList><game><path>{self.raw}</path><image>images/one.png</image></game><game><path>{self.raw}</path><image>images/two.png</image></game></gameList>'.encode())
        report = self.run_map(execute=True)
        self.assertEqual(report['copied'], [])
        self.assertEqual(report['counts']['review'], 2)
        self.assertTrue(all('compete' in row['reason'] for row in report['media']))

    def test_identical_duplicate_proposals_publish_only_once(self):
        self.media('images/one.png', PNG)
        self.media('images/two.png', PNG)
        self.put(self.source, 'gamelist.xml', f'<gameList><game><path>{self.raw}</path><image>images/one.png</image></game><game><path>{self.raw}</path><image>images/two.png</image></game></gameList>'.encode())
        report = self.run_map(execute=True)
        self.assertEqual(report['copied'], ['images/Different Title (USA)-image.png'])
        self.assertEqual(report['counts']['duplicate_proposal'], 1)

    def test_corrupt_or_multi_member_archives_do_not_establish_identity(self):
        self.media()
        for variant in ('damaged', 'multi'):
            with self.subTest(variant=variant):
                if variant == 'damaged':
                    self.put(self.target, self.zipped, b'not ZIP')
                else:
                    self.archive(self.target, self.zipped, self.payload)
                    with zipfile.ZipFile(self.target / self.zipped, 'a') as archive:
                        archive.writestr('second.gb', b'other payload')
                report = self.run_map(execute=True)
                self.assertEqual(report['copied'], [])
                self.assertEqual(len(report['target_rom_errors']), 1)

    def test_payload_limits_and_zero_filled_dumps_are_review_only(self):
        self.media()
        with patch('core.media_mapping.MAX_PAYLOAD_BYTES', 4):
            report = self.run_map(execute=True)
        self.assertEqual(report['copied'], [])
        self.put(self.source, self.raw, b'\0' * 100)
        self.archive(self.target, self.zipped, b'\0' * 100)
        report = self.run_map(execute=True)
        self.assertEqual(report['copied'], [])
        self.assertIn('zero-filled', report['source_rom_errors'][0]['reason'])

    def test_unsafe_xml_references_stop_before_writes(self):
        self.media()
        self.put(self.source, 'gamelist.xml', f'<gameList><game><path>{self.raw}</path><image>../outside.png</image></game></gameList>'.encode())
        before = self.snapshot(self.target)
        with self.assertRaisesRegex(ValueError, 'outside'):
            self.run_map(execute=True)
        self.assertEqual(self.snapshot(self.target), before)

    def test_unassociated_target_media_is_reported_not_removed(self):
        self.media()
        self.put(self.target, 'images/Unrelated-long-name-image.png', PNG)
        report = self.run_map(execute=True)
        self.assertEqual(report['remaining_target_orphan_candidates'], ['images/Unrelated-long-name-image.png'])
        self.assertTrue((self.target / 'images/Unrelated-long-name-image.png').exists())

    def test_report_paths_are_new_and_outside_both_roots(self):
        self.media()
        existing = self.put(self.root, 'existing.json', b'keep')
        with self.assertRaises(FileExistsError):
            self.run_map(execute=True, report_path=existing)
        with self.assertRaisesRegex(ValueError, 'outside both'):
            self.run_map(execute=True, report_path=self.target / 'plan.json')
        with self.assertRaisesRegex(FileNotFoundError, 'Report directory'):
            self.run_map(execute=True, report_path=self.root / 'absent/report.json')
        self.assertEqual(existing.read_bytes(), b'keep')

    def test_gamegear_raw_to_zip_mapping_preserves_nested_target_rom_layout(self):
        source, target = self.root / 'gear-card', self.root / 'gear-master'
        source.mkdir()
        target.mkdir()
        self.put(source, 'Card Name (UE) [!].gg', self.payload)
        self.archive(target, 'nested/NAS Name (USA).zip', self.payload, member='Game.gg')
        self.put(source, 'boxart/Card Name (UE) [!].png', PNG)
        report = map_media(source, target, system='gamegear', extensions={'gg'}, execute=True,
                           progress=lambda _: None)
        self.assertEqual(report['copied'], ['images/nested/NAS Name (USA)-image.png'])
        self.assertEqual((target / report['copied'][0]).read_bytes(), PNG)

    def test_partial_failure_report_preserves_completed_and_original_media(self):
        import core.media_mapping as mapper
        self.media()
        self.media('videos/Old Title (UE) [!]-video.mp4', VIDEO)
        actual_copy = mapper._copy_missing
        calls = []

        def fail_second_copy(*args, **kwargs):
            calls.append(kwargs['destination_relative'])
            if len(calls) == 2:
                raise OSError('fixture publication failure')
            return actual_copy(*args, **kwargs)

        report_path = self.root / 'failed.json'
        with patch('core.media_mapping._copy_missing', side_effect=fail_second_copy):
            with self.assertRaisesRegex(OSError, 'fixture publication failure'):
                self.run_map(execute=True, report_path=report_path)
        report = json.loads(report_path.read_text())
        self.assertEqual(report['status'], 'failed')
        self.assertEqual(report['copied'], ['images/Different Title (USA)-image.png'])
        self.assertTrue((self.target / report['copied'][0]).is_file())
        self.assertTrue((self.target / 'images/Old Title (UE) [!]-image.png').is_file())
        self.assertTrue((self.target / 'videos/Old Title (UE) [!]-video.mp4').is_file())

    def test_source_rom_change_prevents_execution(self):
        self.media()

        def change_after_planning(message):
            if message.startswith('4/4'):
                (self.source / self.raw).write_bytes(b'changed dump')

        before = self.snapshot(self.target)
        with self.assertRaisesRegex(ValueError, 'changed'):
            map_media(self.source, self.target, system='gb', extensions={'gb'}, execute=True,
                      progress=change_after_planning)
        self.assertEqual(self.snapshot(self.target), before)

    def test_end_to_end_mapping_gamelist_generation_then_cleanup(self):
        from core.inventory import run_inventory
        from tools.gen_gamelist import generate_gamelist
        from tools.clean_media import run_clean_media
        self.media()
        self.media('videos/Old Title (UE) [!]-video.mp4', VIDEO)
        self.media('manuals/Old Title (UE) [!]-manual.pdf', PDF)
        self.run_map(execute=True)
        library = self.root / 'library'
        library.mkdir()
        shutil.move(str(self.target), str(library / 'gb'))
        config = {'paths': {'roms': str(library), 'database': str(self.root / 'inventory.sqlite'),
                            'recycle_bin': str(self.root / 'recycle')},
                  'scan': {'excluded_extensions': str(Path(__file__).resolve().parents[1] / 'config/excluded_extensions.yaml')}}
        mappings = {'gb': {'nas': 'gb', 'extensions': ['gb']}}
        with redirect_stdout(io.StringIO()) as output:
            run_inventory(config, systems=['gb'], mappings=mappings)
            generate_gamelist('gb', library, self.root / 'inventory.sqlite')
            cleaned = run_clean_media(config, systems=['gb'], media_folders=['images', 'videos', 'manuals'],
                                      mappings=mappings, execute=True)
        self.assertEqual(cleaned.moved, 3, output.getvalue())
        game = ET.parse(library / 'gb/gamelist.xml').getroot().find('game')
        self.assertEqual(game.findtext('image'), './images/Different Title (USA)-image.png')
        self.assertEqual(game.findtext('video'), './videos/Different Title (USA)-video.mp4')
        self.assertEqual(game.findtext('manual'), './manuals/Different Title (USA)-manual.pdf')
        self.assertTrue((library / 'gb' / game.findtext('image')).is_file())
        self.assertTrue((self.source / self.raw).is_file())

    def test_cli_dispatch_and_help_do_not_require_a_device_profile(self):
        self.media()
        with patch('romcurator.load_config', return_value={'paths': {}}), \
                patch('romcurator._load_configured_mappings', return_value={'gb': {'nas': 'gb', 'extensions': ['gb']}}), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(main(['metadata', 'map-media', '--system', 'gb', '--source', str(self.source),
                                   '--target', str(self.target), '--execute']), 0)
        self.assertTrue((self.target / 'images/Different Title (USA)-image.png').is_file())


if __name__ == '__main__':
    unittest.main()
