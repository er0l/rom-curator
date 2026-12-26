"""Incomplete legacy scans preserve the previous scope's observations."""

from contextlib import closing, redirect_stdout
from dataclasses import replace
import io
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from core.inventory import run_inventory
from core.scanner import iter_rom_files


class InventoryFailureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.roms = self.base / 'roms'
        self.mappings = {name: {'nas': name} for name in ('snes', 'nes')}
        for name in self.mappings:
            (self.roms / name).mkdir(parents=True)
            (self.roms / name / 'Game.rom').write_bytes(b'fixture ROM')
        self.database = self.base / 'inventory.sqlite'
        self.config = {'paths': {'roms': str(self.roms), 'database': str(self.database)}}
        self.scan(timestamp=1000)

    def scan(self, systems=None, timestamp=1002):
        with redirect_stdout(io.StringIO()), patch('core.inventory.time.time', return_value=timestamp):
            return run_inventory(self.config, systems=systems, mappings=self.mappings)

    def snapshot(self, system=None):
        with closing(sqlite3.connect(self.database)) as db:
            suffix = ' WHERE system=?' if system else ''
            args = (system,) if system else ()
            roms = db.execute('SELECT * FROM roms' + suffix + ' ORDER BY path', args).fetchall()
            state = db.execute('SELECT * FROM scan_state' +
                               (' WHERE path IN (SELECT path FROM roms WHERE system=?)' if system else '') +
                               ' ORDER BY path', args).fetchall()
        return roms, state

    def test_stat_error_preserves_rows_and_reports_incomplete_scan(self):
        before = self.snapshot()
        failing = self.roms / 'snes/Game.rom'
        original = Path.stat
        def unreadable(path, *args, **kwargs):
            if path == failing:
                raise PermissionError('simulated NAS read error')
            return original(path, *args, **kwargs)
        output = io.StringIO()
        with patch('pathlib.Path.stat', unreadable), redirect_stdout(output):
            with self.assertRaisesRegex(OSError, 'Cannot inspect inventory file'):
                # Keep stdout here to verify the incomplete-scan diagnostic.
                run_inventory(self.config, systems=['snes'], mappings=self.mappings)
        self.assertIn('previous observations retained', output.getvalue())
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(failing.exists())

    def test_directory_walk_error_cannot_be_treated_as_empty_system(self):
        before = self.snapshot()
        def unreadable(root, *, onerror, **kwargs):
            yield str(root), [], []
            onerror(PermissionError(13, 'Unreadable subtree', str(root / 'data')))
        with patch('core.scanner.os.walk', unreadable):
            with self.assertRaisesRegex(PermissionError, 'Unreadable subtree'):
                self.scan(['snes'])
        self.assertEqual(self.snapshot(), before)

    def test_late_failure_rolls_back_more_than_one_old_commit_batch(self):
        before = self.snapshot()
        record = next(iter_rom_files(self.roms, system='snes'))
        changed = replace(record, size=999, scan_key='999:1002')
        def interrupted(*args, **kwargs):
            for _ in range(1005):
                yield changed
            raise OSError('late NAS read failure')
        with patch('core.inventory.iter_rom_files', interrupted):
            with self.assertRaisesRegex(OSError, 'late NAS read failure'):
                self.scan(['snes'])
        self.assertEqual(self.snapshot(), before)

    def test_successful_prior_system_is_committed_when_next_system_fails(self):
        before_nes = self.snapshot('nes')
        added = self.roms / 'snes/Added.rom'
        added.write_bytes(b'new ROM')
        original = iter_rom_files
        def fail_nes(*args, **kwargs):
            if kwargs['system'] == 'nes':
                raise OSError('NES unavailable')
            yield from original(*args, **kwargs)
        with patch('core.inventory.iter_rom_files', fail_nes):
            with self.assertRaisesRegex(OSError, 'NES unavailable'):
                self.scan(['snes', 'nes'])
        self.assertEqual(self.snapshot('nes'), before_nes)
        with closing(sqlite3.connect(self.database)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM roms WHERE path=?', (str(added),)).fetchone()[0], 1)

    def test_full_library_scan_rolls_back_all_partial_observations(self):
        before = self.snapshot()
        record = next(iter_rom_files(self.roms, system='snes'))
        def interrupted(*args, **kwargs):
            yield replace(record, size=999, scan_key='999:1002')
            raise OSError('another system unreadable')
        with patch('core.inventory.iter_rom_files', interrupted):
            with self.assertRaises(OSError):
                self.scan()
        self.assertEqual(self.snapshot(), before)

    def test_root_identity_change_rolls_back_scan(self):
        before = self.snapshot()
        with patch('core.scanner.os.path.samestat', return_value=False):
            with self.assertRaisesRegex(OSError, 'Inventory root changed'):
                self.scan(['snes'])
        self.assertEqual(self.snapshot(), before)

    def test_successful_complete_scan_still_prunes_actual_missing_files(self):
        (self.roms / 'snes/Game.rom').unlink()
        before_nes = self.snapshot('nes')
        result = self.scan(['snes'])
        self.assertEqual(result.removed_stale, 1)
        self.assertEqual(self.snapshot('snes'), ([], []))
        self.assertEqual(self.snapshot('nes'), before_nes)

    def test_ignored_dangling_symlinks_do_not_make_scan_incomplete(self):
        (self.roms / 'snes/Broken.rom').symlink_to('absent.rom')
        result = self.scan(['snes'])
        self.assertEqual((result.scanned, result.skipped_unchanged, result.removed_stale), (1, 1, 0))

    def test_failure_without_rich_progress_uses_same_rollback(self):
        before = self.snapshot()
        with patch('core.inventory.Progress', None), patch('core.inventory.iter_rom_files', side_effect=OSError('failure')):
            with self.assertRaises(OSError):
                self.scan(['snes'])
        self.assertEqual(self.snapshot(), before)


if __name__ == '__main__':
    unittest.main()
