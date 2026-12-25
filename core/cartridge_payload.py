"""Bounded, stable reads of raw cartridges and single-payload ZIP archives."""

import hashlib
import io
import os
from pathlib import Path
import re
import stat
import zipfile
import zlib

MAX_PAYLOAD_BYTES = 64 * 1024 * 1024
CONTAINERS = {'.zip', '.7z', '.rar', '.gz', '.chd', '.iso', '.cue', '.bin'}


def raw_extensions(values) -> frozenset[str]:
    if not isinstance(values, (list, tuple, set, frozenset)) or not values:
        raise ValueError('A cartridge system needs declared raw ROM extensions')
    result = frozenset('.' + str(value).lower().lstrip('.') for value in values)
    if any(not re.fullmatch(r'\.[a-z0-9]+', value) or value in CONTAINERS for value in result):
        raise ValueError('Only declared raw cartridge extensions are supported')
    return result


def read_payload(path: Path, extensions: frozenset[str]) -> bytes:
    archive = path.suffix.casefold() == '.zip'
    if not archive and path.suffix.casefold() not in extensions:
        raise ValueError('Unsupported raw cartridge format')
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError('Cartridge must be a regular non-symlink file')
    limit = MAX_PAYLOAD_BYTES + (1024 * 1024 if archive else 0)
    if before.st_size > limit:
        raise ValueError('Cartridge exceeds the bounded 64 MiB payload limit')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    def signature(value):
        return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
    with os.fdopen(descriptor, 'rb') as handle:
        if signature(os.fstat(handle.fileno())) != signature(before):
            raise ValueError('Cartridge changed before reading')
        data = handle.read(limit + 1)
        after = os.fstat(handle.fileno())
    # atime can change on read; compare identity, size and modification times.
    if len(data) > limit or signature(before) != signature(after) or signature(before) != signature(path.lstat()):
        raise ValueError('Cartridge changed while reading')
    if archive:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zipped:
                members = [member for member in zipped.infolist() if not member.is_dir()]
                if len(members) != 1 or Path(members[0].filename).suffix.casefold() not in extensions:
                    raise ValueError('ZIP must contain exactly one supported cartridge payload')
                if members[0].file_size > MAX_PAYLOAD_BYTES:
                    raise ValueError('ZIP payload exceeds 64 MiB')
                with zipped.open(members[0]) as payload:
                    data = payload.read(MAX_PAYLOAD_BYTES + 1)
        except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError) as error:
            raise ValueError(f'Cannot read cartridge ZIP: {error}') from error
    if not data or len(data) > MAX_PAYLOAD_BYTES:
        raise ValueError('Cartridge payload is empty or exceeds 64 MiB')
    return data


def payload_digest(path: Path, extensions: frozenset[str]) -> str:
    return hashlib.sha256(read_payload(path, extensions)).hexdigest()


def payload_size(path: Path, extensions: frozenset[str]) -> int:
    return len(read_payload(path, extensions))
