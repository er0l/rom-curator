"""Verify only size-mismatched ZIP pairs, including multi-file arcade archives."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile

from core.archive_compare import archive_members, verify_pair
from core.folder_check import run_folder_check
from romcurator import main


class ArchiveCompareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source, self.target = self.root / 'source', self.root / 'target'
        self.source.mkdir(); self.target.mkdir()
        self.report = self.root / 'review.json'

    def zipped(self, folder, members, *, name='game.zip', comment=b'', compression=zipfile.ZIP_DEFLATED):
        path = folder / name
        with zipfile.ZipFile(path, 'w', compression=compression) as archive:
            for member, data in members:
                archive.writestr(member, data)
            archive.comment = comment
        return path

    def compare(self, **kwargs):
        with redirect_stdout(io.StringIO()):
            return run_folder_check(self.source, self.target, verify_size_mismatches=True, **kwargs)

    def test_compression_order_and_comment_do_not_change_member_identity(self):
        source = self.zipped(self.source, [('rom1.bin', b'rom' * 1000), ('rom2.bin', b'other')],
                             compression=zipfile.ZIP_STORED)
        target = self.zipped(self.target, [('rom2.bin', b'other'), ('rom1.bin', b'rom' * 1000)], comment=b'archive comment')
        before = source.read_bytes(), target.read_bytes()
        result = self.compare(report_path=self.report)
        self.assertEqual(result.verification['counts'], {'identical_members': 1})
        self.assertEqual((source.read_bytes(), target.read_bytes()), before)
        report = json.loads(self.report.read_text())
        self.assertEqual(report['scope'], 'same-name-different-size-only')
        self.assertEqual(len(report['files'][0]['source_members']['rom1.bin']['sha256']), 64)
        self.assertEqual(self.report.stat().st_mode & 0o777, 0o600)

    def test_extra_and_changed_members_are_distinguished(self):
        a = self.zipped(self.source, [('rom.bin', b'good'), ('extra.bin', b'extra')])
        b = self.zipped(self.target, [('rom.bin', b'good')])
        result = verify_pair(a, b)
        self.assertEqual(result['status'], 'source_extra_members')
        self.assertEqual(result['source_only'], ['extra.bin'])
        self.assertEqual(verify_pair(b, a)['status'], 'target_extra_members')
        self.zipped(self.target, [('rom.bin', b'bad')])
        self.assertEqual(verify_pair(a, b)['changed_members'], ['rom.bin'])
        self.assertEqual(verify_pair(a, b)['status'], 'different_members')

    def test_member_names_are_exact_and_case_sensitive(self):
        a = self.zipped(self.source, [('rom.bin', b'good')])
        b = self.zipped(self.target, [('ROM.bin', b'good')])
        result = verify_pair(a, b)
        self.assertEqual(result['status'], 'different_members')
        self.assertEqual(result['changed_members'], [])
        self.assertEqual(result['source_only'], ['rom.bin'])
        self.assertEqual(result['target_only'], ['ROM.bin'])

    def test_equal_size_and_unmatched_files_are_not_hashed(self):
        a = self.source / 'same.zip'; b = self.target / 'same.zip'
        a.write_bytes(b'not even a zip'); b.write_bytes(b'not even a zip')
        (self.source / 'missing.zip').write_bytes(b'also not a zip')
        with patch('core.archive_compare.archive_members', side_effect=AssertionError('must not hash')):
            result = self.compare()
        self.assertEqual(len(result.matched), 1)
        self.assertEqual(len(result.missing_from_target), 1)
        self.assertEqual(result.verification['counts'], {})

    def test_non_zip_is_skipped_and_extension_filter_excludes_xml(self):
        (self.source / 'gamelist.xml').write_text('source')
        (self.target / 'gamelist.xml').write_text('different target')
        self.assertEqual(self.compare().verification['counts'], {'skipped_non_zip': 1})
        self.assertEqual(self.compare(extensions=frozenset({'zip'})).verification['counts'], {})

    def test_duplicate_members_corruption_and_limits_are_errors(self):
        a = self.zipped(self.source, [('rom.bin', b'good')])
        b = self.zipped(self.target, [('rom.bin', b'good')])
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            with zipfile.ZipFile(a, 'a') as archive:
                archive.writestr('rom.bin', b'other')
        self.assertEqual(verify_pair(a, b)['status'], 'error')
        a.write_bytes(b'broken archive')
        self.assertIn('source', verify_pair(a, b)['errors'])
        with patch('core.archive_compare.MAX_MEMBER_BYTES', 2):
            self.assertEqual(verify_pair(a, b)['status'], 'error')
            with self.assertRaisesRegex(ValueError, 'decompression limits'):
                archive_members(b)

    def test_payload_crc_is_checked_by_full_decompression(self):
        a = self.zipped(self.source, [('rom.bin', b'UNIQUEPAYLOAD')], compression=zipfile.ZIP_STORED)
        b = self.zipped(self.target, [('rom.bin', b'UNIQUEPAYLOAD')])
        a.write_bytes(a.read_bytes().replace(b'UNIQUEPAYLOAD', b'BROKENPAYLOAD'))
        self.assertEqual(verify_pair(a, b)['status'], 'error')

    def test_symlinks_repeated_basenames_and_unsafe_reports_refused(self):
        self.zipped(self.source, [('rom.bin', b'good')])
        (self.source / 'nested').mkdir()
        self.zipped(self.source / 'nested', [('rom.bin', b'other')])
        with self.assertRaisesRegex(ValueError, 'Ambiguous repeated filename'):
            self.compare()
        (self.source / 'nested/game.zip').unlink()
        (self.source / 'linked.zip').symlink_to(self.source / 'game.zip')
        with self.assertRaisesRegex(ValueError, 'Symlink'):
            self.compare()
        (self.source / 'linked.zip').unlink()
        self.report.write_text('existing')
        with self.assertRaises(ValueError):
            self.compare(report_path=self.report)
        with self.assertRaises(ValueError):
            self.compare(report_path=self.source / 'report.json')
        with self.assertRaises(ValueError):
            run_folder_check(self.source, self.target, report_path=self.root / 'new.json')

    def test_cli_both_routes_and_error_exit_status(self):
        (self.source / 'bad.zip').write_bytes(b'broken source')
        (self.target / 'bad.zip').write_bytes(b'broken target longer')
        for group in ('import', 'roms'):
            with patch('romcurator.load_config', return_value={}), redirect_stdout(io.StringIO()):
                status = main([group, 'compare', '--source', str(self.source), '--target', str(self.target),
                               '--ext', 'zip', '--verify-size-mismatches'])
            self.assertEqual(status, 1)

    def test_legacy_detail_still_lists_matching_and_missing_files(self):
        (self.source / 'same.zip').write_bytes(b'a'); (self.target / 'same.zip').write_bytes(b'a')
        (self.source / 'missing.zip').write_bytes(b'b')
        output = io.StringIO()
        with patch('core.folder_check.Console', None), redirect_stdout(output):
            run_folder_check(self.source, self.target, detail=True)
        self.assertIn('same.zip', output.getvalue())
        self.assertIn('missing.zip', output.getvalue())
