"""Case consolidation preserves XML ownership and every media payload."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core.media_case import plan_consolidation, run_consolidation
from core.metadata_compare import _scan
from romcurator import main


class MediaCaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'system'
        (self.root / 'images').mkdir(parents=True)
        self.a = self.root / 'images/Game-image.png'
        self.b = self.root / 'images/GAME-image.png'
        self.a.write_bytes(b'referenced image')
        self.b.write_bytes(b'alternative image')
        self.xml = self.root / 'gamelist.xml'
        self.xml.write_text('<gameList><game><path>Game.zip</path>'
                            '<image>./images/Game-image.png</image></game></gameList>')

    def run_cleanup(self, **kwargs):
        with redirect_stdout(io.StringIO()):
            return run_consolidation(self.root, **kwargs)

    def test_preview_preserves_files_and_prefers_xml_reference(self):
        report = Path(self.temp.name) / 'preview.json'
        result = self.run_cleanup(report_path=report)
        self.assertEqual(len(result['moves']), 1)
        self.assertEqual(result['moves'][0]['source'], 'images/GAME-image.png')
        self.assertEqual(result['groups'][0]['keep'], 'images/Game-image.png')
        self.assertTrue(self.a.exists()); self.assertTrue(self.b.exists())
        self.assertFalse((self.root / '.curator-backups').exists())
        self.assertEqual(report.stat().st_mode & 0o777, 0o600)

    def test_execution_preserves_bytes_xml_and_is_idempotent(self):
        before_xml = self.xml.read_bytes()
        result = self.run_cleanup(execute=True)
        target = self.root / result['moves'][0]['target']
        self.assertEqual(target.read_bytes(), b'alternative image')
        self.assertFalse(self.b.exists())
        self.assertEqual(self.a.read_bytes(), b'referenced image')
        self.assertEqual(self.xml.read_bytes(), before_xml)
        self.assertEqual(result['status'], 'complete')
        journal = Path(result['journal'])
        self.assertEqual(journal.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(journal.read_text())['moves'][0]['status'], 'renamed')
        self.assertEqual(len(_scan(self.root)), 2)
        self.assertEqual(self.run_cleanup(execute=True)['moves'], [])

    def test_both_referenced_variants_blocked_including_custom_attributes(self):
        self.xml.write_text('<gameList><game><image>./images/Game-image.png</image>'
                            '<custom asset="images/GAME-image.png" /></game></gameList>')
        report = self.run_cleanup(execute=True)
        self.assertEqual(report['blocked'], 1)
        self.assertEqual(report['moves'], [])
        self.assertTrue(self.a.exists()); self.assertTrue(self.b.exists())

    def test_without_xml_uses_deterministic_keeper_and_available_names(self):
        self.xml.unlink()
        (self.root / 'images/GAME-image-case-alt-1.png').write_bytes(b'keep me')
        report = self.run_cleanup()
        self.assertEqual(report['groups'][0]['keep'], 'images/GAME-image.png')
        self.assertTrue(report['moves'][0]['target'].endswith('Game-image-case-alt-2.png'))

    def test_rom_and_directory_collisions_are_not_renamed(self):
        (self.root / 'Game.zip').write_bytes(b'ROM')
        (self.root / 'GAME.zip').write_bytes(b'other ROM')
        (self.root / 'Images').mkdir()
        report = self.run_cleanup()
        self.assertEqual(report['blocked'], 3)
        self.assertEqual(report['moves'], [])

    def test_changed_xml_before_apply_stops_before_renames(self):
        plan = plan_consolidation(self.root)
        self.xml.write_text('<gameList><game><image>./images/GAME-image.png</image></game></gameList>')
        with patch('core.media_case.plan_consolidation', return_value=plan):
            with self.assertRaisesRegex(ValueError, 'Gamelist changed'):
                self.run_cleanup(execute=True)
        self.assertTrue(self.a.exists()); self.assertTrue(self.b.exists())

    def test_publication_failure_never_removes_original(self):
        with patch('core.media_case.os.link', side_effect=OSError('no link support')):
            with self.assertRaises(OSError):
                self.run_cleanup(execute=True)
        self.assertTrue(self.a.exists()); self.assertTrue(self.b.exists())
        journal = next((self.root / '.curator-backups').glob('media-case-*.json'))
        self.assertEqual(json.loads(journal.read_text())['status'], 'partial')

    def test_changed_xml_after_publication_preserves_both_names(self):
        from core.media_case import _verify_link as real_verify
        def changing_xml(destination, item):
            real_verify(destination, item)
            self.xml.write_text('<gameList><!--changed--></gameList>')
        with patch('core.media_case._verify_link', side_effect=changing_xml):
            with self.assertRaisesRegex(ValueError, 'Gamelist changed'):
                self.run_cleanup(execute=True)
        self.assertTrue(self.b.exists())
        self.assertEqual(len(list((self.root / 'images').iterdir())), 3)

    def test_published_path_cached_timestamps_do_not_cause_false_failures(self):
        from types import SimpleNamespace
        real_lstat = Path.lstat
        def cached_lstat(path, *args, **kwargs):
            result = real_lstat(path, *args, **kwargs)
            if '-case-alt-' in path.name:
                fields = {name: getattr(result, name) for name in dir(result) if name.startswith('st_')}
                fields['st_ctime_ns'] += 1000000
                fields['st_mtime_ns'] += 1000000
                return SimpleNamespace(**fields)
            return result
        with patch.object(Path, 'lstat', cached_lstat):
            result = self.run_cleanup(execute=True)
        self.assertEqual(result['status'], 'complete')
        self.assertEqual((self.root / result['moves'][0]['target']).read_bytes(), b'alternative image')

    def test_report_and_symlink_guards(self):
        with self.assertRaises(ValueError):
            self.run_cleanup(report_path=self.root / 'report.json')
        report = Path(self.temp.name) / 'existing.json'
        report.write_text('{}')
        with self.assertRaises(ValueError):
            self.run_cleanup(report_path=report)
        (self.root / 'images/link.png').symlink_to(self.a)
        with self.assertRaisesRegex(ValueError, 'Symlink'):
            self.run_cleanup()

    def test_malformed_xml_is_preserved_and_cli_dispatches(self):
        self.xml.write_text('broken XML')
        with self.assertRaises(ValueError):
            self.run_cleanup(execute=True)
        self.assertTrue(self.b.exists())
        with patch('romcurator.load_config', return_value={}), \
                patch('core.media_case.run_consolidation', return_value={'blocked': 0}) as run:
            self.assertEqual(main(['metadata', 'consolidate-case', '--target', str(self.root), '--execute']), 0)
        run.assert_called_once_with(self.root, execute=True, report_path=None)
