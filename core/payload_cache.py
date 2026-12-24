"""Local persistent cache for verified ROM payload digests.

File stats are an optimization, not proof that file contents have not changed.
Only successful full payload reads are cached; force rehashing when required.
"""

import json
import os
from pathlib import Path
import sqlite3
import stat
from typing import Callable

CACHE_VERSION = 'gba-payload-sha256-v1'


def default_cache_path() -> Path:
    location = Path(os.environ.get('XDG_CACHE_HOME', '')).expanduser()
    base = location if location.is_absolute() else Path.home() / '.cache'
    return base / 'rom-curator' / 'payload-hashes.sqlite'


def _fingerprint(path: Path) -> str:
    observed = path.lstat()
    if not stat.S_ISREG(observed.st_mode):
        raise ValueError(f'Payload cache requires a regular non-symlink ROM: {path}')
    return json.dumps([observed.st_dev, observed.st_ino, observed.st_size,
                       observed.st_mtime_ns, observed.st_ctime_ns])


class PayloadHashCache:
    """Cache by absolute path, format version and filesystem/file identity."""

    def __init__(self, path: Path | None, *, rehash: bool = False,
                 warning: Callable[[str], None] = print):
        self.path = path
        self.rehash = rehash
        self.hits = 0
        self.hashed = 0
        self.connection = None
        self.warning = warning

    def __enter__(self):
        if self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                # Refuse symlink cache files; new files must be private.
                flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
                try:
                    descriptor = os.open(self.path, flags, 0o600)
                except FileExistsError:
                    if self.path.is_symlink() or not self.path.is_file():
                        raise OSError('Cache path is not a regular file')
                else:
                    os.close(descriptor)
                self.connection = sqlite3.connect(self.path, timeout=5)
                self.connection.execute('CREATE TABLE IF NOT EXISTS payloads ('
                                        'path TEXT PRIMARY KEY, version TEXT NOT NULL, '
                                        'fingerprint TEXT NOT NULL, sha256 TEXT NOT NULL)')
                self.connection.execute('CREATE TABLE IF NOT EXISTS payload_sizes ('
                                        'path TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, bytes INTEGER NOT NULL)')
                self.connection.commit()
            except (OSError, sqlite3.Error) as exc:
                self._disable(exc)
        return self

    def _disable(self, error: Exception) -> None:
        if self.connection is not None:
            self.connection.close()
            self.connection = None
        self.warning(f'Hash cache unavailable; reading payloads directly: {error}')

    def __exit__(self, *args):
        if self.connection is not None:
            self.connection.close()
            self.connection = None

    def digest(self, path: Path, compute: Callable[[Path], str], *, version: str | None = None) -> str:
        version = version or CACHE_VERSION
        path = path.absolute()
        before = _fingerprint(path)
        if self.connection is not None and not self.rehash:
            try:
                row = self.connection.execute(
                    'SELECT sha256 FROM payloads WHERE path=? AND version=? AND fingerprint=?',
                    (str(path), version, before)).fetchone()
                if row and len(row[0]) == 64 and all(c in '0123456789abcdef' for c in row[0]):
                    if _fingerprint(path) != before:
                        raise ValueError(f'ROM changed during cache lookup: {path}')
                    self.hits += 1
                    return row[0]
            except sqlite3.Error as exc:
                self._disable(exc)
        # Remove an old entry before a forced/changed-file read. Failed reads
        # must never leave a previously successful digest eligible for reuse.
        if self.connection is not None:
            try:
                self.connection.execute('DELETE FROM payloads WHERE path=?', (str(path),))
                self.connection.commit()
            except sqlite3.Error as exc:
                self._disable(exc)
        result = compute(path)
        if _fingerprint(path) != before:
            raise ValueError(f'ROM changed while hashing: {path}')
        self.hashed += 1
        if self.connection is not None:
            try:
                self.connection.execute('INSERT OR REPLACE INTO payloads VALUES (?, ?, ?, ?)',
                                        (str(path), version, before, result))
                self.connection.commit()
            except sqlite3.Error as exc:
                self._disable(exc)
        return result

    def payload_size(self, path: Path, compute: Callable[[Path], int]) -> int:
        """Reuse validated GBA member sizes without repeated NAS ZIP seeks.

        Call after a successful payload digest; this is an observation cache,
        never independent proof of readable or unchanged contents.
        """
        path = path.absolute()
        before = _fingerprint(path)
        if self.connection is not None and not self.rehash:
            try:
                row = self.connection.execute(
                    'SELECT bytes FROM payload_sizes WHERE path=? AND fingerprint=?',
                    (str(path), before)).fetchone()
                if row and type(row[0]) is int and row[0] > 0:
                    if _fingerprint(path) != before:
                        raise ValueError(f'ROM changed during size cache lookup: {path}')
                    return row[0]
            except sqlite3.Error as exc:
                self._disable(exc)
        size = compute(path)
        if _fingerprint(path) != before:
            raise ValueError(f'ROM changed while observing payload size: {path}')
        if self.connection is not None:
            try:
                self.connection.execute('INSERT OR REPLACE INTO payload_sizes VALUES (?, ?, ?)',
                                        (str(path), before, size))
                self.connection.commit()
            except sqlite3.Error as exc:
                self._disable(exc)
        return size

    def summary(self) -> dict:
        return {'path': str(self.path) if self.path else None, 'hits': self.hits,
                'hashed': self.hashed, 'rehash': self.rehash,
                'available': self.connection is not None}
