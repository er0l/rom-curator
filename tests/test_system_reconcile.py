"""Incoming reconciliation across file, disc-set and directory-based systems."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

import yaml

from core.device_reconcile import apply_plan, plan_system, run_reconciliation
from core.payload_cache import PayloadHashCache
from core.rom_identity import game_digest, observation
from romcurator import main

PNG = b'\x89PNG\r\n\x1a\n' + b'fixture image' * 4
VIDEO = b'\x00\x00\x00\x18ftypmp42' + b'fixture video' * 4


class SystemReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.nas = self.root / 'nas'
        self.card = self.root / 'card'
        self.mappings = self.root / 'mappings'
        (self.mappings / 'layouts').mkdir(parents=True)
        (self.root / 'profiles').mkdir()
        self.config = {'_config_dir': str(self.root), 'paths': {
            'roms': str(self.nas), 'mappings': str(self.mappings / 'systems.yaml'),
            'profiles': str(self.root / 'profiles'), 'reports': str(self.root / 'reports'),
            'payload_hash_cache': str(self.root / 'cache.sqlite')}}
        self.configure({'amigacd32': {'nas': 'amigacd32'}, 'snes': {'nas': 'snes'}})

    def configure(self, mappings, layout=None):
        (self.mappings / 'systems.yaml').write_text(yaml.safe_dump(mappings))
        (self.mappings / 'layouts/unofficialos.yaml').write_text(yaml.safe_dump(
            layout or {system: [system] for system in mappings}))
        (self.root / 'profiles/handheld.yaml').write_text(yaml.safe_dump({
            'name': 'handheld', 'target': 'unofficialos', 'include_systems': list(mappings)}))

    def fixture(self, system='amigacd32', name='Game.lha', payload=b'game bytes', alias=None):
        nas, card = self.nas / system, self.card / (alias or system)
        for folder in (nas, card):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(payload)
        (nas / 'gamelist.xml').write_text(f'<gameList><game><path>./{name}</path><name>NAS name</name><favorite>true</favorite></game></gameList>')
        (card / 'gamelist.xml').write_text(f'<gameList><game><path>./{name}</path><desc>Scraped description</desc><video>./videos/Game-video.mp4</video><playcount>5</playcount></game></gameList>')
        (card / 'videos').mkdir(exist_ok=True)
        (card / 'videos/Game-video.mp4').write_bytes(VIDEO)
        return nas, card

    def plan(self, system='amigacd32', aliases=None, **kwargs):
        return plan_system(self.nas / system, self.card, aliases or [system],
                           system=system, progress=lambda *a, **kw: None, **kwargs)

    def test_amigacd32_imports_video_and_links_xml_without_device_writes(self):
        nas, card = self.fixture()
        before = {p.relative_to(card): p.read_bytes() for p in card.rglob('*') if p.is_file()}
        plan, original, staged = self.plan()
        self.assertEqual(plan['counts']['matched'], 1)
        self.assertEqual(plan['media'][0]['action'], 'copy')
        self.assertFalse((nas / 'videos').exists())
        self.assertTrue(apply_plan(plan, original, staged))
        self.assertEqual((nas / 'videos/Game-video.mp4').read_bytes(), VIDEO)
        game = ET.parse(nas / 'gamelist.xml').find('game')
        self.assertEqual(game.findtext('video'), './videos/Game-video.mp4')
        self.assertEqual(game.findtext('name'), 'NAS name')
        self.assertEqual(game.findtext('favorite'), 'true')
        self.assertIsNone(game.find('playcount'))
        self.assertEqual(before, {p.relative_to(card): p.read_bytes() for p in card.rglob('*') if p.is_file()})
        self.assertTrue(list((nas / '.curator-backups').glob('*.xml')))

    def test_generic_extensions_and_large_streamed_file(self):
        for extension in ('.sfc', '.nes', '.chd', '.iso', '.7z', '.nds'):
            with self.subTest(extension=extension):
                nas, card = self.fixture(name='Game' + extension)
                plan, _, _ = self.plan()
                self.assertEqual(plan['counts']['matched'], 1)
        for path in (nas / ('Game' + extension), card / ('Game' + extension)):
            with path.open('wb') as handle:
                handle.truncate(65 * 1024 * 1024)
        self.assertEqual(self.plan()[0]['counts']['matched'], 1)

    def test_different_archive_packaging_is_not_assumed_equivalent(self):
        nas, card = self.fixture(name='Game.zip')
        for path, compression in ((nas / 'Game.zip', zipfile.ZIP_STORED),
                                  (card / 'Game.zip', zipfile.ZIP_DEFLATED)):
            with zipfile.ZipFile(path, 'w', compression=compression) as archive:
                archive.writestr('Game.sfc', b'same payload' * 20)
        plan, _, _ = self.plan()
        self.assertEqual(plan['counts']['matched'], 0)
        self.assertEqual(plan['conflicts'][0]['field'], 'ROM')
        self.assertFalse(plan['media'])

    def test_cue_track_contents_are_required_and_revalidated(self):
        nas, card = self.fixture(name='Game.cue', payload=b'FILE "Track 01.bin" BINARY\n TRACK 01 MODE1/2352\n')
        for folder in (nas, card):
            (folder / 'Track 01.bin').write_bytes(b'actual disc data')
        plan, original, staged = self.plan()
        self.assertEqual(plan['counts']['matched'], 1)
        (card / 'Track 01.bin').write_bytes(b'different disc data')
        with self.assertRaisesRegex(ValueError, 'ROM changed'):
            apply_plan(plan, original, staged)
        plan, _, _ = self.plan()
        self.assertEqual(plan['conflicts'][0]['field'], 'ROM')
        (card / 'Track 01.bin').unlink()
        self.assertEqual(self.plan()[0]['errors'][0]['field'], 'ROM')

    def test_multidisc_playlist_and_gdi_dependencies(self):
        nas, card = self.fixture(name='Game.m3u', payload=b'Disc/Disc.gdi\n')
        for folder in (nas, card):
            (folder / 'Disc').mkdir()
            (folder / 'Disc/Disc.gdi').write_text('1\n1 0 4 2352 "track 01.bin" 0\n')
            (folder / 'Disc/track 01.bin').write_bytes(b'track')
        self.assertEqual(self.plan()[0]['counts']['matched'], 1)
        (card / 'Disc/track 01.bin').write_bytes(b'other track')
        self.assertEqual(self.plan()[0]['counts']['matched'], 0)

    def test_descriptor_escape_and_symlink_are_refused(self):
        nas, card = self.fixture(name='Game.cue', payload=b'FILE "../../outside.bin" BINARY\n')
        (self.root / 'outside.bin').write_bytes(b'outside')
        self.assertEqual(self.plan()[0]['errors'][0]['field'], 'ROM')
        for folder in (nas, card):
            (folder / 'Game.cue').write_text('FILE "track.bin" BINARY\n')
            (folder / 'track.bin').symlink_to(self.root / 'outside.bin')
        with self.assertRaisesRegex(ValueError, 'Symlink'):
            observation(card / 'Game.cue', card)

    def test_folder_game_includes_nested_data_and_detects_new_files(self):
        nas, card = self.fixture(system='dos', name='Game/data.bin')
        for folder in (nas, card):
            xml = (folder / 'gamelist.xml').read_text().replace('./Game/data.bin', './Game')
            (folder / 'gamelist.xml').write_text(xml)
            (folder / 'Game/subdir').mkdir()
            (folder / 'Game/subdir/other.dat').write_bytes(b'other data')
            (folder / 'Game/subdir/empty-marker').touch()
        plan, original, staged = self.plan('dos', folder_based=True)
        self.assertEqual(plan['counts']['matched'], 1)
        self.assertEqual(plan['media'][0]['action'], 'copy')
        (card / 'Game/subdir/extra.dat').write_bytes(b'extra')
        with self.assertRaisesRegex(ValueError, 'ROM changed'):
            apply_plan(plan, original, staged)
        self.assertEqual(self.plan('dos', folder_based=True)[0]['counts']['matched'], 0)

    def test_dotted_game_directory_keeps_its_full_media_stem(self):
        nas, card = self.fixture(system='dos', name='Game.v1/Game.exe')
        for folder in (nas, card):
            xml = (folder / 'gamelist.xml').read_text().replace('./Game.v1/Game.exe', './Game.v1')
            (folder / 'gamelist.xml').write_text(xml)
        plan, original, staged = self.plan('dos', folder_based=True)
        self.assertEqual(plan['media'][0]['path'], 'videos/Game.v1-video.mp4')
        self.assertTrue(apply_plan(plan, original, staged))
        self.assertEqual((nas / 'videos/Game.v1-video.mp4').read_bytes(), VIDEO)

    def test_folder_descriptors_include_dependencies_outside_game_directory(self):
        nas, card = self.fixture(system='dos', name='Game/Disc.cue', payload=b'FILE "../track.bin" BINARY\n')
        for folder in (nas, card):
            (folder / 'track.bin').write_bytes(b'track')
            (folder / 'gamelist.xml').write_text((folder / 'gamelist.xml').read_text().replace('./Game/Disc.cue', './Game'))
        self.assertEqual(self.plan('dos', folder_based=True)[0]['counts']['matched'], 1)
        (card / 'track.bin').write_bytes(b'changed')
        self.assertEqual(self.plan('dos', folder_based=True)[0]['counts']['matched'], 0)

    def test_launcher_requires_complete_game_directory(self):
        self.fixture(name='Game.sh', payload=b'#!/bin/sh\nrun other-data\n')
        plan, _, _ = self.plan()
        self.assertIn('Launcher dependencies', plan['errors'][0]['reason'])
        self.assertFalse(plan['fills'])

    def test_multi_alias_competing_claims_are_not_imported(self):
        self.fixture(alias='cd32')
        self.fixture(alias='amiga')
        plan, _, _ = self.plan(aliases=['cd32', 'amiga'])
        self.assertEqual(plan['counts']['unmatched'], 2)
        self.assertEqual(plan['counts']['matched'], 0)

    def test_multiple_aliases_and_nested_absolute_device_paths(self):
        nas, card = self.fixture(alias='arcade/cd32')
        xml = (card / 'gamelist.xml').read_text().replace('./Game.lha', '/storage/roms/arcade/cd32/Game.lha')
        (card / 'gamelist.xml').write_text(xml)
        other = self.card / 'second'
        other.mkdir()
        (other / 'gamelist.xml').write_text('<gameList/>')
        plan, original, staged = self.plan(aliases=['arcade/cd32', 'second'])
        self.assertEqual(plan['matched'][0]['game'], 'arcade/cd32/Game.lha')
        self.assertTrue(apply_plan(plan, original, staged))
        self.assertEqual((nas / 'videos/Game-video.mp4').read_bytes(), VIDEO)

    def test_multi_system_report_preview_then_execute_and_cache_reuse(self):
        self.fixture()
        self.fixture(system='snes', name='Game.sfc')
        preview = self.root / 'preview.json'
        applied = self.root / 'applied.json'
        with redirect_stdout(io.StringIO()):
            run_reconciliation(self.config, 'handheld', ['amigacd32', 'snes'], dest=str(self.card), report=str(preview))
            with patch('core.rom_identity.hashlib.sha256', wraps=__import__('hashlib').sha256):
                run_reconciliation(self.config, 'handheld', ['amigacd32', 'snes'], dest=str(self.card), report=str(applied), execute=True)
        report = json.loads(applied.read_text())
        self.assertEqual(report['mode'], 'library-bootstrap-import')
        self.assertEqual(report['status'], 'complete')
        self.assertEqual(report['hash_cache']['hits'], 4)
        self.assertEqual(report['counts']['media'], 2)
        self.assertTrue(all(p['status'] == 'complete' for p in report['systems']))
        self.assertEqual(json.loads(preview.read_text())['status'], 'preview')

    def test_default_selection_skips_absent_systems_and_explicit_missing_fails(self):
        self.fixture()
        report = self.root / 'all.json'
        with redirect_stdout(io.StringIO()):
            run_reconciliation(self.config, 'handheld', None, dest=str(self.card), report=str(report))
        data = json.loads(report.read_text())
        self.assertEqual(data['skipped_systems'][0]['system'], 'snes')
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, 'snes: NAS folder unavailable'):
            run_reconciliation(self.config, 'handheld', ['snes'], dest=str(self.card))

    def test_multi_system_malformed_xml_prevents_all_writes(self):
        nas, _ = self.fixture()
        _, card = self.fixture(system='snes', name='Game.sfc')
        (card / 'gamelist.xml').write_text('<broken')
        with redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
            run_reconciliation(self.config, 'handheld', None, dest=str(self.card), execute=True)
        self.assertFalse((nas / 'videos').exists())
        self.assertNotIn('Scraped description', (nas / 'gamelist.xml').read_text())

    def test_partial_multi_system_failure_journals_completed_system(self):
        nas, _ = self.fixture()
        self.fixture(system='snes', name='Game.sfc')
        report = self.root / 'partial.json'
        def apply(item, original, staged, **kwargs):
            if item['system'] == 'snes':
                raise OSError('simulated disk failure')
            return apply_plan(item, original, staged, **kwargs)
        with redirect_stdout(io.StringIO()), patch('core.device_reconcile.apply_plan', side_effect=apply), \
             self.assertRaisesRegex(OSError, 'disk failure'):
            run_reconciliation(self.config, 'handheld', ['amigacd32', 'snes'], dest=str(self.card), report=str(report), execute=True)
        outcome = json.loads(report.read_text())
        self.assertEqual(outcome['status'], 'failed')
        self.assertEqual([p['status'] for p in outcome['systems']], ['complete', 'failed'])
        self.assertEqual((nas / 'videos/Game-video.mp4').read_bytes(), VIDEO)

    def test_repeat_import_does_not_duplicate_changes_or_replace_existing_video(self):
        nas, _ = self.fixture()
        plan, original, staged = self.plan()
        apply_plan(plan, original, staged)
        self.assertFalse(self.plan()[0]['fills'])
        self.assertFalse(self.plan()[0]['media'])
        (nas / 'videos/Game-video.mp4').write_bytes(VIDEO + b'existing different copy')
        plan, original, staged = self.plan()
        self.assertFalse(plan['media'])
        self.assertIn('NAS and device media sizes differ; NAS retained', [r.get('reason') for r in plan['conflicts']])
        apply_plan(plan, original, staged)
        self.assertEqual((nas / 'videos/Game-video.mp4').read_bytes(), VIDEO + b'existing different copy')

    def test_default_selection_reports_missing_xml_without_creating_it(self):
        self.fixture()
        nas, card = self.fixture(system='snes', name='Game.sfc')
        (nas / 'gamelist.xml').unlink()
        report = self.root / 'missing-xml.json'
        with redirect_stdout(io.StringIO()):
            run_reconciliation(self.config, 'handheld', None, dest=str(self.card), report=str(report))
        self.assertEqual(json.loads(report.read_text())['skipped_systems'][0]['reason'], 'NAS gamelist.xml unavailable')
        self.assertFalse((nas / 'gamelist.xml').exists())

    def test_raw_cache_namespace_does_not_reuse_gba_payload_hash(self):
        nas, _ = self.fixture()
        path = nas / 'Game.lha'
        with PayloadHashCache(self.root / 'hashes.sqlite') as cache:
            cache.digest(path, lambda p: 'a' * 64)
            value = game_digest(path, nas, cache=cache)
            self.assertNotEqual(value, 'a' * 64)
            self.assertEqual(cache.hits, 0)
            self.assertEqual(game_digest(path, nas, cache=cache), value)
            self.assertEqual(cache.hits, 1)

    def test_verbose_preview_lists_game_actions_without_values_or_writes(self):
        nas, card = self.fixture()
        xml = card / 'gamelist.xml'
        xml.write_text(xml.read_text().replace('</game>', '<name>Another scraped title</name></game>'))
        quiet, detailed = io.StringIO(), io.StringIO()
        with redirect_stdout(quiet):
            baseline = plan_system(nas, self.card, ['amigacd32'], system='amigacd32')[0]
        with redirect_stdout(detailed):
            plan = plan_system(nas, self.card, ['amigacd32'], system='amigacd32', verbose=True)[0]
        output = detailed.getvalue()
        self.assertNotIn('CHECK 1/', quiet.getvalue())
        self.assertNotIn('PLAN COPY', quiet.getvalue())
        self.assertIn('amigacd32: CHECK 1/1 Game.lha', output)
        self.assertIn('MATCH -> Game.lha', output)
        self.assertIn('PLAN FILL desc', output)
        self.assertIn('PLAN COPY video: videos/Game-video.mp4 -> videos/Game-video.mp4', output)
        self.assertIn('KEEP personal playcount', output)
        self.assertIn('KEEP conflict name:', output)
        self.assertNotIn('Scraped description', output)
        self.assertNotIn('Another scraped title', output)
        self.assertNotIn('COPIED', output)
        for category in ('counts', 'matched', 'fills', 'media', 'personal'):
            self.assertEqual(plan[category], baseline[category])
        self.assertFalse((nas / 'videos').exists())

    def test_verbose_distinguishes_linking_local_video_from_copying(self):
        nas, _ = self.fixture()
        (nas / 'videos').mkdir()
        video = nas / 'videos/Game-video.mp4'
        video.write_bytes(VIDEO)
        with redirect_stdout(output := io.StringIO()):
            plan, original, staged = plan_system(nas, self.card, ['amigacd32'], system='amigacd32', verbose=True)
        self.assertIn('PLAN LINK video: ./videos/Game-video.mp4', output.getvalue())
        with redirect_stdout(output := io.StringIO()):
            apply_plan(plan, original, staged, verbose=True)
        self.assertIn('LINKED video: Game.lha -> ./videos/Game-video.mp4', output.getvalue())
        self.assertNotIn('COPIED video:', output.getvalue())
        self.assertEqual(video.read_bytes(), VIDEO)

    def test_verbose_execute_prints_completed_actions_after_xml_publication(self):
        self.fixture()
        plan, original, staged = self.plan()
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertTrue(apply_plan(plan, original, staged, verbose=True))
        text = output.getvalue()
        self.assertIn('COPYING video: Game.lha -> videos/Game-video.mp4', text)
        self.assertIn('COPIED video: videos/Game-video.mp4 (XML update pending)', text)
        self.assertIn('FILLED desc: Game.lha', text)
        self.assertIn('LINKED video: Game.lha -> videos/Game-video.mp4', text)
        self.assertIn('GAMELIST updated:', text)
        self.assertLess(text.index('COPIED video:'), text.index('LINKED video:'))
        with redirect_stdout(output := io.StringIO()):
            apply_plan(*self.plan(), verbose=True)
        self.assertIn('GAMELIST unchanged:', output.getvalue())
        self.assertNotIn('FILLED ', output.getvalue())

    def test_verbose_failed_xml_write_does_not_claim_fields_or_links_completed(self):
        self.fixture()
        plan, original, staged = self.plan()
        output = io.StringIO()
        with redirect_stdout(output), patch('core.device_reconcile.write_gamelist', side_effect=OSError('write failure')), \
             self.assertRaisesRegex(OSError, 'write failure'):
            apply_plan(plan, original, staged, verbose=True)
        self.assertIn('COPIED video:', output.getvalue())
        self.assertNotIn('FILLED ', output.getvalue())
        self.assertNotIn('LINKED ', output.getvalue())
        self.assertNotIn('GAMELIST updated', output.getvalue())

    def test_verbose_reports_missing_mismatched_and_invalid_items(self):
        nas, card = self.fixture()
        (card / 'Game.lha').unlink()
        with redirect_stdout(output := io.StringIO()):
            plan_system(nas, self.card, ['amigacd32'], system='amigacd32', verbose=True)
        self.assertIn('SKIP ROM: device ROM missing', output.getvalue())
        (card / 'Game.lha').write_bytes(b'other game')
        with redirect_stdout(output := io.StringIO()):
            plan_system(nas, self.card, ['amigacd32'], system='amigacd32', verbose=True)
        self.assertIn('KEEP conflict ROM: ROM identity differs', output.getvalue())
        (card / 'Game.lha').write_bytes((nas / 'Game.lha').read_bytes())
        (card / 'videos/Game-video.mp4').write_bytes(b'<html>invalid video</html>')
        with redirect_stdout(output := io.StringIO()):
            plan_system(nas, self.card, ['amigacd32'], system='amigacd32', verbose=True)
        self.assertIn('ERROR video: missing/invalid device media', output.getvalue())

    def test_cli_verbose_reconciliation_and_scope_guard(self):
        nas, _ = self.fixture()
        config = self.root / 'config.yaml'
        config.write_text(yaml.safe_dump(self.config))
        report = self.root / 'verbose.json'
        command = ['--config', str(config), 'device', 'sync', 'handheld',
                   '--systems', 'amigacd32', '--dest', str(self.card), '--verbose']
        with redirect_stdout(output := io.StringIO()):
            self.assertEqual(main(command + ['--reconcile', '--no-hash-cache', '--reconcile-report', str(report)]), 0)
        self.assertIn('CHECK 1/1 Game.lha', output.getvalue())
        self.assertIn('PLAN COPY video:', output.getvalue())
        self.assertEqual(json.loads(report.read_text())['status'], 'preview')
        self.assertFalse((nas / 'videos').exists())
        with redirect_stdout(io.StringIO()), patch('core.workflows.sync_device') as outgoing:
            self.assertEqual(main(command), 1)
        outgoing.assert_not_called()


if __name__ == '__main__':
    unittest.main()
