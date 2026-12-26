"""Read-only verification of multi-file ZIP contents, independent of compression."""

from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import zipfile
import zlib

MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_MEMBER_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_MEMBERS = 8192


def _signature(value):
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)


def archive_members(path: Path) -> dict:
    """Fully decompress each member and hash bytes; never extract to disk."""
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_ARCHIVE_BYTES:
        raise ValueError('ZIP must be a regular non-symlink file no larger than 256 MiB')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as handle:
        if _signature(os.fstat(handle.fileno())) != _signature(before):
            raise ValueError('ZIP changed before reading')
        data = handle.read(MAX_ARCHIVE_BYTES + 1)
        if len(data) > MAX_ARCHIVE_BYTES or _signature(os.fstat(handle.fileno())) != _signature(before):
            raise ValueError('ZIP changed while reading')
    members = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        if not entries or len(entries) > MAX_MEMBERS:
            raise ValueError('ZIP is empty or has more than 8192 file members')
        if len({entry.filename for entry in entries}) != len(entries):
            raise ValueError('ZIP contains duplicate member names')
        if any(entry.file_size > MAX_MEMBER_BYTES for entry in entries) or sum(entry.file_size for entry in entries) > MAX_TOTAL_BYTES:
            raise ValueError('ZIP exceeds decompression limits (512 MiB/member, 2 GiB total)')
        total = 0
        for entry in entries:
            checksum = hashlib.sha256()
            size = 0
            with archive.open(entry) as payload:
                while chunk := payload.read(1024 * 1024):
                    size += len(chunk)
                    total += len(chunk)
                    if size > MAX_MEMBER_BYTES or total > MAX_TOTAL_BYTES:
                        raise ValueError('ZIP exceeded decompression limits while reading')
                    checksum.update(chunk)
            if size != entry.file_size:
                raise ValueError('ZIP member size differs from its declared size')
            members[entry.filename] = {'bytes': size, 'sha256': checksum.hexdigest()}
    if _signature(path.lstat()) != _signature(before):
        raise ValueError('ZIP changed during verification')
    return members


def verify_pair(source: Path, target: Path) -> dict:
    result = {'file': source.name, 'source': str(source), 'target': str(target)}
    if source.suffix.lower() != '.zip' or target.suffix.lower() != '.zip':
        return dict(result, status='skipped_non_zip')
    errors = {}
    for label, path in (('source', source), ('target', target)):
        try:
            result[label + '_members'] = archive_members(path)
        except (OSError, ValueError, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError) as error:
            errors[label] = str(error)
    if errors:
        return dict(result, status='error', errors=errors)
    source_members, target_members = result['source_members'], result['target_members']
    source_only = sorted(source_members.keys() - target_members.keys())
    target_only = sorted(target_members.keys() - source_members.keys())
    changed = sorted(name for name in source_members.keys() & target_members.keys()
                     if source_members[name] != target_members[name])
    if not source_only and not target_only and not changed:
        status = 'identical_members'
    elif not target_only and not changed:
        status = 'source_extra_members'
    elif not source_only and not changed:
        status = 'target_extra_members'
    else:
        status = 'different_members'
    return dict(result, status=status, source_only=source_only, target_only=target_only,
                changed_members=changed)


def verify_mismatches(rows, *, progress=print) -> dict:
    results = []
    for number, (name, source, source_size, target, target_size) in enumerate(rows, 1):
        row = verify_pair(source, target)
        row.update(source_bytes=source_size, target_bytes=target_size)
        results.append(row)
        if number == 1 or number % 10 == 0 or number == len(rows):
            progress(f'ZIP payload verification: {number}/{len(rows)} size mismatches', flush=True)
    return {'scope': 'same-name-different-size-only',
            'counts': dict(Counter(row['status'] for row in results)), 'files': results}


def save_report(path: Path, report: dict) -> None:
    with open(path, 'x', opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
        json.dump(report, handle, indent=2)
        handle.write('\n')
