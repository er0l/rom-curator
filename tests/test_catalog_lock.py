"""Catalog lock permissions remain usable across NAS/root and laptop runs."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core.catalog import _catalog_lock


class CatalogLockTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / 'inventory.sqlite'
        self.database.write_bytes(b'fixture')
        self.database.chmod(0o664)
        self.lock = self.database.with_name('inventory.sqlite.catalog.lock')

    def test_new_lock_inherits_database_group_permissions_and_root_owner(self):
        owner = self.database.stat()
        with patch('core.catalog.os.geteuid', return_value=0), patch('core.catalog.os.fchown') as chown:
            with _catalog_lock(self.database):
                self.assertEqual(self.lock.stat().st_mode & 0o777, 0o660)
            self.assertEqual(chown.call_args.args[1:], (owner.st_uid, owner.st_gid))

    def test_existing_lock_inode_preserved_and_active_writer_refused(self):
        with _catalog_lock(self.database):
            inode = self.lock.stat().st_ino
            with self.assertRaisesRegex(ValueError, 'Another catalog'):
                with _catalog_lock(self.database):
                    self.fail('Concurrent lock acquired')
        with _catalog_lock(self.database):
            self.assertEqual(self.lock.stat().st_ino, inode)

    def test_permission_failure_explains_nas_ownership_without_unlinking(self):
        with patch('core.catalog.os.open', side_effect=[FileExistsError(), PermissionError()]), \
                self.assertRaisesRegex(ValueError, 'match its owner/group'):
            with _catalog_lock(self.database):
                self.fail('Permission failure ignored')
