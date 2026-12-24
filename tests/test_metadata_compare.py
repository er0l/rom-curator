"""Metadata consolidation uses disposable trees, with no library/provider I/O."""

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core.metadata_compare import run_metadata_compare
from romcurator import main


class MetadataCompareTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / 'source'
        self.target = self.root / 'target'
        self.source.mkdir()
        self.target.mkdir()

    def put(self, root, relative, data):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def compare(self, **kwargs):
        return run_metadata_compare(self.source, self.target, progress=lambda _: None, **kwargs)

    def snapshot(self, root):
        return {p.relative_to(root).as_posix(): p.read_bytes()
                for p in root.rglob('*') if p.is_file()}

    def test_preview_checks_contents_and_relative_paths_without_writes(self):
        self.put(self.source, 'images/Game.png', b'image')
        self.put(self.target, 'images/Game.png', b'image')
        self.put(self.source, 'images/Variant.png', b'AAAA')
        self.put(self.target, 'images/Variant.png', b'BBBB')
        self.put(self.source, 'manuals/Game.pdf', b'manual')
        self.put(self.target, 'manuals/Extra.pdf', b'extra')
        self.put(self.source, 'videos/sub/Game.mp4', b'video')
        self.put(self.target, 'videos/Game.mp4', b'video')
        before = self.snapshot(self.root)
        result = self.compare(detail=True)
        self.assertEqual(result.identical, ['images/Game.png'])
        self.assertEqual([a.relative for a, _ in result.different], ['images/Variant.png'])
        self.assertEqual([a.relative for a in result.missing], ['manuals/Game.pdf', 'videos/sub/Game.mp4'])
        self.assertEqual(result.target_only, ['manuals/Extra.pdf', 'videos/Game.mp4'])
        self.assertEqual(result.copied, [])
        self.assertEqual(before, self.snapshot(self.root))

    def test_execute_only_copies_missing_media_and_rerun_is_idempotent(self):
        self.put(self.source, 'gba/images/sub/Game.PNG', b'artwork')
        self.put(self.source, 'gba/videos/Game.mp4', b'video')
        self.put(self.source, 'gba/manuals/Game.pdf', b'manual')
        self.put(self.source, 'gba/images/Conflict.png', b'source artwork')
        self.put(self.target, 'gba/images/Conflict.png', b'target artwork')
        self.put(self.target, 'snes/manuals/Extra.pdf', b'keep extra')
        self.put(self.source, 'gba/gamelist.xml', b'source XML')
        self.put(self.target, 'gba/gamelist.xml', b'target XML')
        self.put(self.source, 'snes/gamelist.xml', b'XML with no target copy')
        self.put(self.source, 'gba/Game.zip', b'ROM')
        self.put(self.source, '.curator-backups/images/Backup.png', b'backup')
        self.put(self.source, 'gba/saves/Game.png', b'save data')
        source_before, target_before = self.snapshot(self.source), self.snapshot(self.target)
        result = self.compare(execute=True)
        self.assertEqual(result.copied, ['gba/images/sub/Game.PNG', 'gba/manuals/Game.pdf', 'gba/videos/Game.mp4'])
        for path in result.copied:
            self.assertEqual((self.target / path).read_bytes(), (self.source / path).read_bytes())
        self.assertEqual(source_before, self.snapshot(self.source))
        self.assertEqual(self.snapshot(self.target), {**target_before, **{p: source_before[p] for p in result.copied}})
        self.assertEqual(self.compare(execute=True).copied, [])
        self.assertFalse(any(p.name.endswith('.part') for p in self.target.rglob('*')))

    def test_media_directories_do_not_require_a_profile_or_gamelist(self):
        self.put(self.source, 'Nested/Cover.webp', b'cover')
        self.assertEqual(self.compare(execute=True).copied, ['Nested/Cover.webp'])

    def test_empty_media_directories_explain_zero_results(self):
        (self.source / 'images').mkdir()
        (self.source / 'videos').mkdir()
        self.put(self.source, 'Game.zip', b'ROM')
        self.put(self.source, 'gamelist.xml', b'XML')
        messages = []
        result = run_metadata_compare(self.source, self.target, progress=messages.append)
        self.assertEqual(result.missing, [])
        self.assertIn('Source media files found: 0', messages)
        self.assertTrue(any('No supported media files found in source' in message for message in messages))
        self.assertEqual(list(self.target.iterdir()), [])

    def test_same_basename_in_different_directories_is_preserved(self):
        self.put(self.source, 'images/one/Game.png', b'one')
        self.put(self.source, 'images/two/Game.png', b'two')
        result = self.compare(execute=True)
        self.assertEqual(len(result.copied), 2)
        self.assertEqual((self.target / 'images/one/Game.png').read_bytes(), b'one')
        self.assertEqual((self.target / 'images/two/Game.png').read_bytes(), b'two')

    def test_casing_and_parent_file_conflicts_are_reported_without_overwrites(self):
        self.put(self.source, 'images/Game.png', b'image')
        self.put(self.target, 'Images/other.png', b'other')
        self.put(self.source, 'manuals/Game.pdf', b'manual')
        self.put(self.target, 'manuals', b'not a directory')
        self.put(self.source, 'videos/Game.mp4', b'video')
        (self.target / 'videos/Game.mp4').mkdir(parents=True)
        before = self.snapshot(self.target)
        result = self.compare(execute=True)
        self.assertEqual(len(result.blocked), 3)
        self.assertEqual(result.copied, [])
        self.assertEqual(before, self.snapshot(self.target))
        self.assertFalse((self.target / 'images').exists())

    def test_source_casing_collisions_fail_before_any_copy(self):
        self.put(self.source, 'images/Game.png', b'one')
        self.put(self.source, 'images/game.png', b'two')
        with self.assertRaisesRegex(ValueError, 'Ambiguous path casing'):
            self.compare(execute=True)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_symlink_roots_directories_and_media_files_are_refused(self):
        outside = self.root / 'outside'
        outside.mkdir()
        linked = self.root / 'linked'
        linked.symlink_to(self.source, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symlink|Symlink'):
            run_metadata_compare(linked, self.target, execute=True)
        for root, relative, link_target in (
            (self.source, 'images', outside),
            (self.target, 'images', outside),
            (self.source, 'Cover.png', outside / 'missing.png'),
            (self.target, 'Cover.png', outside / 'missing.png'),
        ):
            with self.subTest(root=root, relative=relative):
                path = root / relative
                path.symlink_to(link_target)
                try:
                    with self.assertRaisesRegex(ValueError, 'Symlink'):
                        self.compare(execute=True)
                finally:
                    path.unlink()
        self.assertEqual(list(outside.iterdir()), [])

    def test_missing_or_overlapping_roots_fail_without_creating_target(self):
        with self.assertRaises(NotADirectoryError):
            run_metadata_compare(self.source, self.root / 'absent', execute=True)
        self.assertFalse((self.root / 'absent').exists())
        for target in (self.source, self.source / 'nested'):
            target.mkdir(exist_ok=True)
            with self.assertRaisesRegex(ValueError, 'non-overlapping'):
                run_metadata_compare(self.source, target, execute=True)

    def test_changed_source_fails_preflight_before_copying_any_file(self):
        self.put(self.source, 'one.png', b'one')
        changed = self.put(self.source, 'two.png', b'two')

        def change_after_comparison(message):
            if message.startswith('Blocked paths:'):
                changed.write_bytes(b'new bytes')

        with self.assertRaisesRegex(ValueError, 'changed'):
            run_metadata_compare(self.source, self.target, execute=True, progress=change_after_comparison)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_publication_cannot_clobber_a_concurrently_created_target(self):
        self.put(self.source, 'Game.png', b'source artwork')
        link = os.link

        def concurrent_create(source, destination):
            destination.write_bytes(b'new target artwork')
            return link(source, destination)

        with patch('core.metadata_compare.os.link', side_effect=concurrent_create):
            with self.assertRaises(FileExistsError):
                self.compare(execute=True)
        self.assertEqual((self.target / 'Game.png').read_bytes(), b'new target artwork')
        self.assertEqual([p.name for p in self.target.iterdir()], ['Game.png'])

    def test_copy_failure_never_publishes_partial_data(self):
        self.put(self.source, 'Game.png', b'image')
        with patch('core.metadata_compare.os.link', side_effect=OSError('publication failed')):
            with self.assertRaisesRegex(OSError, 'publication failed'):
                self.compare(execute=True)
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertEqual((self.source / 'Game.png').read_bytes(), b'image')

    def test_copy_verification_tolerates_cached_path_timestamps_on_network_storage(self):
        self.put(self.source, 'images/Game.png', b'artwork')
        real_stat = Path.stat

        def cached_path_stat(path, *args, **kwargs):
            observed = real_stat(path, *args, **kwargs)
            if path.name.startswith('.metadata-copy-'):
                # Model a CIFS pathname cache lagging behind the open handle.
                values = {key: getattr(observed, key) for key in
                          ('st_mode', 'st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns')}
                values['st_mtime_ns'] -= 1_000_000_000
                values['st_ctime_ns'] -= 1_000_000_000
                return SimpleNamespace(**values)
            return observed

        with patch.object(Path, 'stat', new=cached_path_stat):
            result = self.compare(execute=True)
        self.assertEqual(result.copied, ['images/Game.png'])
        self.assertEqual((self.target / 'images/Game.png').read_bytes(), b'artwork')

    def test_corrupted_staged_bytes_are_rejected_before_publication(self):
        from core.metadata_compare import _verify_staged
        self.put(self.source, 'Game.png', b'artwork')

        def corrupt_copy(handle, item):
            handle.seek(0)
            handle.write(b'CORRUPT')
            handle.flush()
            _verify_staged(handle, item)

        with patch('core.metadata_compare._verify_staged', side_effect=corrupt_copy):
            with self.assertRaisesRegex(ValueError, 'Copied metadata verification failed'):
                self.compare(execute=True)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_replaced_staging_path_is_rejected_before_publication(self):
        from core.metadata_compare import _verify_staged
        self.put(self.source, 'Game.png', b'artwork')

        def replace_path(handle, item):
            _verify_staged(handle, item)
            path = next(self.target.glob('.metadata-copy-*.part'))
            path.unlink()
            path.write_bytes(b'replaced')

        with patch('core.metadata_compare._verify_staged', side_effect=replace_path):
            with self.assertRaisesRegex(ValueError, 'Staged metadata path changed'):
                self.compare(execute=True)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_cli_dispatch_previews_then_copies_and_does_not_touch_xml(self):
        self.put(self.source, 'images/Game.png', b'art')
        self.put(self.source, 'gamelist.xml', b'XML')
        argv = ['metadata', 'compare', '--source', str(self.source), '--target', str(self.target), '--detail']
        with patch('romcurator.load_config', return_value={}), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(argv), 0)
            self.assertFalse((self.target / 'images').exists())
            self.assertIn('MISSING images/Game.png', output.getvalue())
            self.assertEqual(main([*argv, '--execute']), 0)
        self.assertEqual((self.target / 'images/Game.png').read_bytes(), b'art')
        self.assertFalse((self.target / 'gamelist.xml').exists())

    def test_cli_returns_failure_when_an_output_path_is_blocked(self):
        self.put(self.source, 'images/Game.png', b'art')
        self.put(self.target, 'images', b'occupied')
        with patch('romcurator.load_config', return_value={}), redirect_stdout(io.StringIO()):
            self.assertEqual(main(['metadata', 'compare', '--source', str(self.source),
                                   '--target', str(self.target), '--execute']), 1)

    def test_cli_requires_both_roots_without_loading_configuration(self):
        with patch('romcurator.load_config', side_effect=AssertionError('Must fail before config')), \
                redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(['metadata', 'compare', '--source', str(self.source)])


if __name__ == '__main__':
    unittest.main()
