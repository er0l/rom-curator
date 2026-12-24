"""ROM consolidation identity, recovery and stale-plan boundaries."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from core.rom_import import apply, audit
from romcurator import main


class RomImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source, self.target = self.root / 'card/gba', self.root / 'master/gba'
        self.source.mkdir(parents=True)
        self.target.mkdir(parents=True)
        self.cache = self.root / 'cache.sqlite'
        self.recycle = self.root / 'recycle'
        self.result = self.root / 'result.json'
        self.quiet = lambda *args, **kwargs: None
        self.patcher = patch('core.rom_import.default_cache_path', return_value=self.cache)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def zip(self, root, name, data, level=6):
        path = root / (name + '.zip')
        with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=level) as archive:
            archive.writestr(name + '.gba', data)
        return path

    def audit(self, **kwargs):
        return audit(self.source, self.target, cache_path=self.cache, progress=self.quiet, **kwargs)

    def apply(self, plan, **kwargs):
        return apply(plan, recycle=self.recycle, result=self.result, progress=self.quiet, **kwargs)

    def test_classify_payloads_not_zip_names_sizes(self):
        data = b'rom payload' * 2000
        self.zip(self.source, 'same', data, 1)
        self.zip(self.target, 'same', data, 9)
        self.zip(self.source, 'renamed', b'other game')
        (self.target / 'different-name.gba').write_bytes(b'other game')
        self.zip(self.source, 'new', b'new game')
        self.zip(self.source, 'zero', b'working game')
        self.zip(self.target, 'zero', bytes(400))
        self.zip(self.source, 'conflict', b'device game')
        self.zip(self.target, 'conflict', b'master game')
        self.zip(self.source, 'broken-master', b'device copy')
        (self.target / 'broken-master.zip').write_bytes(b'not zip')
        self.zip(self.source, 'bad-source', bytes(300))
        plan = self.audit()
        self.assertEqual(plan['counts'], {'review_source': 1, 'review_difference': 2,
                         'add_missing': 1, 'identical': 2, 'recover_zero_filled': 1})
        self.assertEqual(self.audit()['hash_cache']['hashed'], 0)
        self.assertGreater(self.audit()['hash_cache']['hits'], 0)
        with patch('core.rom_import.payload_size', side_effect=AssertionError('Cached member size must be reused')):
            self.assertEqual(self.audit()['counts'], plan['counts'])

    def test_recovery_recycles_original_and_preserves_card(self):
        source = self.zip(self.source, 'zero', b'real game' * 200)
        destination = self.zip(self.target, 'zero', bytes(2048))
        original, incoming = destination.read_bytes(), source.read_bytes()
        plan = self.audit()
        outcome = self.apply(plan, recover_zero_filled=True)
        self.assertEqual(outcome['status'], 'complete')
        self.assertEqual(destination.read_bytes(), incoming)
        self.assertEqual(source.read_bytes(), incoming)
        self.assertEqual(Path(outcome['operations'][0]['recycled_to']).read_bytes(), original)
        self.assertTrue(self.result.is_file())

    def test_add_and_recovery_are_independently_selected(self):
        self.zip(self.source, 'new', b'new ROM')
        self.zip(self.source, 'zero', b'recovery data')
        self.zip(self.target, 'zero', bytes(100))
        outcome = self.apply(self.audit(), add_missing=True)
        self.assertEqual(len(outcome['operations']), 1)
        self.assertTrue((self.target / 'new.zip').exists())
        self.assertEqual(self.audit()['counts']['recover_zero_filled'], 1)

    def test_source_duplicates_do_not_produce_duplicate_additions(self):
        self.zip(self.source, 'first', b'duplicate')
        self.zip(self.source, 'second', b'duplicate')
        self.assertEqual(self.audit()['counts'], {'add_missing': 1, 'duplicate_incoming': 1})

    def test_recovery_takes_priority_over_renamed_duplicate_addition(self):
        self.zip(self.source, 'a-new-name', b'working game')
        self.zip(self.source, 'z-zero', b'working game')
        self.zip(self.target, 'z-zero', bytes(100))
        self.assertEqual(self.audit()['counts'], {'duplicate_incoming': 1, 'recover_zero_filled': 1})

    def test_zero_counterpart_is_repaired_even_if_renamed_readable_copy_exists(self):
        self.zip(self.source, 'game', b'working game')
        self.zip(self.target, 'game', bytes(100))
        self.zip(self.target, 'renamed', b'working game')
        self.assertEqual(self.audit()['counts'], {'recover_zero_filled': 1})

    def test_all_files_including_unlisted_master_are_audited(self):
        self.zip(self.target, 'master-only-zero', bytes(100))
        (self.source / 'unsupported.7z').write_bytes(b'7z')
        (self.target / '.hidden').mkdir()
        (self.target / '.hidden/a.gba').write_bytes(b'hidden')
        (self.target / 'images').mkdir()
        (self.target / 'images/a.zip').write_bytes(b'art archive')
        plan = self.audit()
        self.assertEqual(len(plan['master']), 1)
        self.assertEqual(plan['master'][0]['status'], 'zero_filled')
        self.assertEqual(plan['incoming'][0]['status'], 'unsupported')

    def test_changed_or_edited_plan_is_rejected_before_rom_writes(self):
        self.zip(self.source, 'a', b'game')
        plan = self.audit()
        changed = deepcopy(plan)
        changed['actions'][0]['target'] = '../escape.zip'
        with self.assertRaisesRegex(ValueError, 'stale or edited'):
            self.apply(changed, add_missing=True)
        self.assertFalse(self.result.exists())
        (self.target / 'a.zip').write_bytes(b'new master file')
        with self.assertRaisesRegex(ValueError, 'stale or edited'):
            self.apply(plan, add_missing=True)

    def test_source_mutation_and_ambiguous_names(self):
        self.zip(self.source, 'a', b'game')
        plan = self.audit()
        self.zip(self.source, 'a', b'changed game')
        with self.assertRaisesRegex(ValueError, 'stale or edited'):
            self.apply(plan, add_missing=True)
        self.zip(self.target, 'a', bytes(30))
        (self.target / 'a.gba').write_bytes(bytes(30))
        self.assertEqual(self.audit()['counts'], {'review_difference': 1})

    def test_publication_race_never_overwrites_new_target(self):
        self.zip(self.source, 'a', b'game')
        plan = self.audit()
        import os
        original_link = os.link
        def raced_link(src, dst):
            Path(dst).write_bytes(b'concurrent writer')
            return original_link(src, dst)
        with patch('core.rom_import.os.link', side_effect=raced_link):
            with self.assertRaises(FileExistsError):
                self.apply(plan, add_missing=True)
        self.assertEqual((self.target / 'a.zip').read_bytes(), b'concurrent writer')
        self.assertIn('partial', self.result.read_text())

    def test_failed_staged_verification_leaves_master_untouched(self):
        self.zip(self.source, 'a', b'game')
        plan = self.audit()
        with patch('core.rom_import.rom_digest', return_value='0' * 64):
            with self.assertRaisesRegex(ValueError, 'verification failed'):
                self.apply(plan, add_missing=True)
        self.assertFalse((self.target / 'a.zip').exists())

    def test_symlinks_and_unsafe_output_paths(self):
        (self.source / 'a.gba').symlink_to(self.target / 'outside.gba')
        plan = self.audit()
        self.assertEqual(plan['counts'], {'review_source': 1})
        with self.assertRaises(ValueError):
            apply(plan, recycle=self.recycle, result=self.target / 'result.json', add_missing=True)
        with self.assertRaises(ValueError):
            audit(self.source, self.target, cache_path=self.target / 'cache.sqlite')
        with self.assertRaises(ValueError):
            audit(self.source, self.source, cache_path=self.cache)

    def test_execute_requires_explicit_selection_and_new_result(self):
        self.zip(self.source, 'a', b'game')
        plan = self.audit()
        with self.assertRaises(ValueError):
            self.apply(plan)
        self.result.write_text('{}')
        with self.assertRaises(FileExistsError):
            self.apply(plan, add_missing=True)
        self.assertFalse((self.target / 'a.zip').exists())

    def test_cli_preview_and_plan_show_do_not_modify_roms(self):
        self.zip(self.source, 'a', b'game')
        report = self.root / 'plan.json'
        config = {'paths': {'roms': str(self.target.parent), 'payload_hash_cache': str(self.cache),
                            'recycle_bin': str(self.recycle)}}
        with patch('romcurator.load_config', return_value=config), redirect_stdout(io.StringIO()):
            self.assertEqual(main(['import', 'roms', '--source', str(self.source.parent),
                                   '--systems', 'gba', '--report', str(report)]), 0)
            self.assertEqual(main(['import', 'roms', '--plan', str(report)]), 0)
        self.assertTrue(report.exists())
        self.assertFalse((self.target / 'a.zip').exists())
