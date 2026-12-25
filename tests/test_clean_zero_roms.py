"""Verify zero-only selection, fresh checks and lossless recycling."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from core.rom_import import SCHEMA
from romcurator import main
from tools.clean_zero_roms import run_clean_zero


class CleanZeroTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'roms'
        self.gba = self.root / 'gba'
        self.gba.mkdir(parents=True)
        self.recycle = self.base / 'recycle'

    def zipped(self, name, data):
        path = self.gba / name
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('game.gba', data)
        return path

    def report(self, names):
        path = self.base / 'audit.json'
        path.write_text(json.dumps({'schema': SCHEMA, 'system': 'gba',
                                    'target': str(self.gba),
                                    'master': [{'path': n, 'status': 'zero_filled'} for n in names]}))
        return path

    def run_cleanup(self, **kwargs):
        return run_clean_zero(self.root, self.recycle, system='gba', **kwargs)

    def test_scan_preview_and_execute_preserve_other_files_and_backup(self):
        raw = self.gba / 'zero.gba'
        raw.write_bytes(bytes(512))
        zero = self.zipped('zero.zip', bytes(1024))
        original = zero.read_bytes()
        self.zipped('good.zip', bytes(100) + b'valid')
        (self.gba / 'empty.gba').touch()
        (self.gba / 'broken.zip').write_bytes(b'not a zip')
        (self.gba / 'gamelist.xml').write_text('<gameList/>')
        (self.gba / 'images').mkdir()
        (self.gba / 'images' / 'ignore.gba').write_bytes(bytes(100))
        preview = self.run_cleanup()
        self.assertEqual(len(preview['operations']), 2)
        self.assertTrue(raw.exists())
        self.assertFalse(self.recycle.exists())
        result = self.run_cleanup(execute=True)
        self.assertEqual(result['status'], 'complete')
        self.assertFalse(raw.exists())
        self.assertFalse(zero.exists())
        backed = next(r for r in result['operations'] if r['path'] == 'zero.zip')
        self.assertEqual(Path(backed['recycled_to']).read_bytes(), original)
        for name in ('good.zip', 'empty.gba', 'broken.zip', 'gamelist.xml', 'images/ignore.gba'):
            self.assertTrue((self.gba / name).exists())
        self.assertEqual(self.run_cleanup(execute=True)['operations'], [])

    def test_report_skips_absent_and_rechecks_changed_payload(self):
        zero = self.zipped('changed.zip', b'valid')
        report = self.report(['missing.zip', 'changed.zip'])
        with self.assertRaisesRegex(ValueError, 'no longer entirely zero'):
            self.run_cleanup(from_report=report, execute=True)
        self.assertTrue(zero.exists())
        self.assertFalse(self.recycle.exists())
        result = self.run_cleanup(from_report=self.report(['missing.zip']))
        self.assertEqual(result['already_absent'], ['missing.zip'])

    def test_unsafe_report_and_recycle_refused(self):
        for name in ('../escape.gba', '/absolute.gba'):
            with self.assertRaises(ValueError):
                self.run_cleanup(from_report=self.report([name]), execute=True)
        outside = self.base / 'outside.gba'
        outside.write_bytes(bytes(100))
        (self.gba / 'link.gba').symlink_to(outside)
        with self.assertRaises(ValueError):
            self.run_cleanup(from_report=self.report(['link.gba']), execute=True)
        with self.assertRaises(ValueError):
            run_clean_zero(self.root, self.root / 'recycle', system='gba')
        wrong = self.report([])
        data = json.loads(wrong.read_text())
        data['target'] = '/somewhere/else/gba'
        wrong.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            self.run_cleanup(from_report=wrong)

    def test_zip_extra_files_and_failed_backup_never_remove_original(self):
        zero = self.zipped('zero.zip', bytes(100))
        report = self.report(['zero.zip'])
        with patch('tools.clean_zero_roms.shutil.copyfileobj', side_effect=OSError('copy failed')):
            with self.assertRaises(OSError):
                self.run_cleanup(from_report=report, execute=True)
        self.assertTrue(zero.exists())
        journals = list(self.recycle.glob('*/result.json'))
        self.assertEqual(json.loads(journals[0].read_text())['status'], 'partial')
        with zipfile.ZipFile(zero, 'a') as archive:
            archive.writestr('other.gbc', b'valid')
        with self.assertRaisesRegex(ValueError, 'additional files'):
            self.run_cleanup(from_report=report, execute=True)
        self.assertTrue(zero.exists())

    def test_grouped_cli_dispatch(self):
        config = {'paths': {'roms': str(self.root), 'recycle_bin': str(self.recycle)}}
        with patch('romcurator.load_config', return_value=config), \
                patch('tools.clean_zero_roms.run_clean_zero') as cleanup:
            self.assertEqual(main(['roms', 'clean-zero', '--systems', 'gba',
                                   '--from-report', '/tmp/audit.json', '--execute']), 0)
        cleanup.assert_called_once_with(self.root, self.recycle, system='gba', execute=True,
                                        from_report=Path('/tmp/audit.json'))
