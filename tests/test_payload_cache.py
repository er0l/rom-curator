"""Persistent payload hashing honors file identity, failures and forced reads."""

import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from core.payload_cache import PayloadHashCache, default_cache_path


class PayloadCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cache = self.root / 'cache/hashes.sqlite'
        self.rom = self.root / 'game.gba'
        self.rom.write_bytes(b'original')
        self.compute = Mock(side_effect=lambda p: hashlib.sha256(p.read_bytes()).hexdigest())

    def test_persistent_hit_does_not_read_payload(self):
        with PayloadHashCache(self.cache) as cache:
            expected = cache.digest(self.rom, self.compute)
            self.assertEqual(cache.summary()['hashed'], 1)
        with PayloadHashCache(self.cache) as cache:
            self.assertEqual(cache.digest(self.rom, self.compute), expected)
            self.assertEqual(cache.summary()['hits'], 1)
        self.assertEqual(self.compute.call_count, 1)
        self.assertEqual(self.cache.stat().st_mode & 0o777, 0o600)

    def test_same_size_edit_with_restored_mtime_invalidates_by_ctime(self):
        with PayloadHashCache(self.cache) as cache:
            old = cache.digest(self.rom, self.compute)
            before = self.rom.stat()
            self.rom.write_bytes(b'modified')
            os.utime(self.rom, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertNotEqual(cache.digest(self.rom, self.compute), old)
        self.assertEqual(self.compute.call_count, 2)

    def test_replacement_remount_identity_and_algorithm_version_invalidate(self):
        with PayloadHashCache(self.cache) as cache:
            cache.digest(self.rom, self.compute)
            replacement = self.root / 'replacement'
            replacement.write_bytes(self.rom.read_bytes())
            os.replace(replacement, self.rom)
            cache.digest(self.rom, self.compute)
            with patch('core.payload_cache.CACHE_VERSION', 'new-version'):
                cache.digest(self.rom, self.compute)
        self.assertEqual(self.compute.call_count, 3)
        # A different filesystem identity must also miss even at the same path.
        with PayloadHashCache(self.cache) as cache:
            cache.connection.execute("UPDATE payloads SET fingerprint='other-filesystem'")
            cache.connection.commit()
            cache.digest(self.rom, self.compute)
        self.assertEqual(self.compute.call_count, 4)

    def test_rehash_and_failed_rehash_remove_previous_success(self):
        with PayloadHashCache(self.cache) as cache:
            cache.digest(self.rom, self.compute)
        with PayloadHashCache(self.cache, rehash=True) as cache:
            cache.digest(self.rom, self.compute)
        self.assertEqual(self.compute.call_count, 2)
        with PayloadHashCache(self.cache, rehash=True) as cache:
            with self.assertRaises(ValueError):
                cache.digest(self.rom, Mock(side_effect=ValueError('broken ZIP')))
        with PayloadHashCache(self.cache) as cache:
            cache.digest(self.rom, self.compute)
            self.assertEqual(cache.hits, 0)
        self.assertEqual(self.compute.call_count, 3)

    def test_failure_or_concurrent_change_is_not_cached(self):
        with PayloadHashCache(self.cache) as cache:
            with self.assertRaises(ValueError):
                cache.digest(self.rom, Mock(side_effect=ValueError('bad payload')))
            def mutate(path):
                path.write_bytes(b'changed during read')
                return 'a' * 64
            with self.assertRaisesRegex(ValueError, 'changed while hashing'):
                cache.digest(self.rom, mutate)
            self.assertEqual(cache.connection.execute('SELECT COUNT(*) FROM payloads').fetchone()[0], 0)

    def test_disabled_and_damaged_cache_fall_back_to_fresh_hash(self):
        with PayloadHashCache(None) as cache:
            cache.digest(self.rom, self.compute)
        self.assertFalse(self.cache.exists())
        self.cache.parent.mkdir()
        self.cache.write_text('not sqlite')
        warning = Mock()
        with PayloadHashCache(self.cache, warning=warning) as cache:
            cache.digest(self.rom, self.compute)
            self.assertFalse(cache.summary()['available'])
        warning.assert_called_once()
        self.assertEqual(self.compute.call_count, 2)

    def test_payload_sizes_reuse_and_invalidate_with_file_identity(self):
        compute_size = Mock(side_effect=lambda p: p.stat().st_size)
        with PayloadHashCache(self.cache) as cache:
            cache.digest(self.rom, self.compute)
            self.assertEqual(cache.payload_size(self.rom, compute_size), 8)
            self.assertEqual(cache.payload_size(self.rom, compute_size), 8)
        self.assertEqual(compute_size.call_count, 1)
        self.rom.write_bytes(b'new')
        with PayloadHashCache(self.cache) as cache:
            cache.digest(self.rom, self.compute)
            self.assertEqual(cache.payload_size(self.rom, compute_size), 3)
        with PayloadHashCache(self.cache, rehash=True) as cache:
            self.assertEqual(cache.payload_size(self.rom, compute_size), 3)
        self.assertEqual(compute_size.call_count, 3)

    def test_default_xdg_and_symlink_guard(self):
        with patch.dict(os.environ, {'XDG_CACHE_HOME': str(self.root)}):
            self.assertEqual(default_cache_path(), self.root / 'rom-curator/payload-hashes.sqlite')
        self.cache.parent.mkdir()
        self.cache.symlink_to(self.rom)
        with PayloadHashCache(self.cache, warning=lambda m: None) as cache:
            cache.digest(self.rom, self.compute)
            self.assertIsNone(cache.connection)
        self.assertEqual(self.rom.read_bytes(), b'original')


if __name__ == '__main__':
    unittest.main()
