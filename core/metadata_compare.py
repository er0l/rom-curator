"""Compare metadata trees and copy missing files without replacing target data."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import stat
import tempfile
from typing import BinaryIO

from core.media import safe_path


METADATA_EXTENSIONS = frozenset({
    '.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.svg', '.avif',
    '.mp4', '.avi', '.mkv', '.webm', '.mov', '.pdf',
})
PERSONAL_DIRECTORIES = frozenset({'save', 'saves', 'states', 'savestates', 'savegames'})


@dataclass(frozen=True)
class MetadataFile:
    relative: str
    size: int
    signature: tuple[int, ...]
    sha256: str = ''


@dataclass
class MetadataComparison:
    source: Path
    target: Path
    identical: list[str] = field(default_factory=list)
    different: list[tuple[MetadataFile, MetadataFile]] = field(default_factory=list)
    missing: list[MetadataFile] = field(default_factory=list)
    target_only: list[str] = field(default_factory=list)
    blocked: list[tuple[str, str]] = field(default_factory=list)
    copied: list[str] = field(default_factory=list)


def _signature(observed: os.stat_result) -> tuple[int, ...]:
    return (observed.st_dev, observed.st_ino, observed.st_size,
            observed.st_mtime_ns, observed.st_ctime_ns)


def _root(value: Path) -> Path:
    root = Path(os.path.abspath(value.expanduser()))
    safe_path(Path(root.anchor), root.relative_to(root.anchor).as_posix())
    if not root.is_dir():
        raise NotADirectoryError(f'Metadata root is not an existing directory: {root}')
    return root


def _metadata(path: Path) -> bool:
    return path.suffix.casefold() in METADATA_EXTENSIONS


def _scan(root: Path) -> dict[str, MetadataFile]:
    files = {}
    casing = {}

    def walk_error(error: OSError) -> None:
        raise error

    for directory, subdirs, names in os.walk(root, followlinks=False, onerror=walk_error):
        subdirs[:] = sorted(name for name in subdirs
                            if not name.startswith('.') and name.casefold() not in PERSONAL_DIRECTORIES)
        for name in [*subdirs, *sorted(names)]:
            if name.startswith('.'):
                continue
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            # Record directory casing too: Images/a.png and images/b.png must
            # not become separate output trees on case-insensitive cards.
            key = relative.casefold()
            if key in casing and casing[key] != relative:
                raise ValueError(f'Ambiguous path casing: {casing[key]} / {relative} in {root}')
            casing[key] = relative
            if path.is_symlink():
                if name in subdirs or _metadata(path):
                    raise ValueError(f'Symlink metadata paths are not supported: {path}')
                continue
            if name in subdirs or not _metadata(path):
                continue
            observed = path.stat(follow_symlinks=False)
            if not stat.S_ISREG(observed.st_mode):
                raise ValueError(f'Metadata is not a regular file: {path}')
            files[relative] = MetadataFile(relative, observed.st_size, _signature(observed))
    return files


def _unchanged(root: Path, item: MetadataFile) -> Path:
    path = safe_path(root, item.relative)
    observed = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(observed.st_mode) or _signature(observed) != item.signature:
        raise ValueError(f'Metadata changed during comparison: {path}')
    return path


def _hash(root: Path, item: MetadataFile) -> MetadataFile:
    path = _unchanged(root, item)
    digest = hashlib.sha256()
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as handle:
        if _signature(os.fstat(handle.fileno())) != item.signature:
            raise ValueError(f'Metadata changed before reading: {path}')
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
        if _signature(os.fstat(handle.fileno())) != item.signature:
            raise ValueError(f'Metadata changed while reading: {path}')
    _unchanged(root, item)
    return MetadataFile(item.relative, item.size, item.signature, digest.hexdigest())


def _destination(root: Path, relative: str, *, create_parents: bool = False) -> Path:
    """Refuse occupied paths, including differently cased parent directories."""
    path = safe_path(root, relative)
    current = root
    parts = Path(relative).parts
    for index, part in enumerate(parts):
        if current.is_dir():
            with os.scandir(current) as entries:
                for entry in entries:
                    if entry.name.casefold() == part.casefold() and entry.name != part:
                        raise ValueError(f'Target casing conflict: {current / entry.name} / {part}')
        current = safe_path(current, part)
        exists = current.exists()
        if index == len(parts) - 1:
            if exists:
                raise FileExistsError(f'Target path already exists: {current}')
        elif exists and not current.is_dir():
            raise ValueError(f'Target parent is not a directory: {current}')
        elif not exists and create_parents:
            current.mkdir()
    return path


def _verify_staged(handle: BinaryIO, item: MetadataFile) -> None:
    """Read back our private staging handle without cached pathname timestamps."""
    handle.seek(0)
    digest = hashlib.sha256()
    size = 0
    while chunk := handle.read(1024 * 1024):
        digest.update(chunk)
        size += len(chunk)
    if size != item.size or digest.hexdigest() != item.sha256:
        raise ValueError(f'Copied metadata verification failed: {item.relative}')


def _copy_missing(source: Path, target: Path, item: MetadataFile, *,
                  destination_relative: str | None = None) -> None:
    origin = _unchanged(source, item)
    destination_relative = destination_relative or item.relative
    destination = _destination(target, destination_relative, create_parents=True)
    descriptor, temporary = tempfile.mkstemp(prefix='.metadata-copy-', suffix='.part', dir=destination.parent)
    try:
        digest = hashlib.sha256()
        with os.fdopen(descriptor, 'w+b') as output:
            source_descriptor = os.open(origin, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(source_descriptor, 'rb') as handle:
                if _signature(os.fstat(handle.fileno())) != item.signature:
                    raise ValueError(f'Source metadata changed before copying: {origin}')
                while chunk := handle.read(1024 * 1024):
                    output.write(chunk)
                    digest.update(chunk)
                if _signature(os.fstat(handle.fileno())) != item.signature:
                    raise ValueError(f'Source metadata changed while copying: {origin}')
            output.flush()
            os.fchmod(output.fileno(), 0o644)
            os.fsync(output.fileno())
            if digest.hexdigest() != item.sha256:
                raise ValueError(f'Source metadata contents changed: {origin}')
            # CIFS can return stale timestamps via stat(path) just after writing
            # and chmod. Verify bytes through the original handle, not _hash's
            # external-file snapshot checks. Source checks remain unchanged.
            _verify_staged(output, item)
            _unchanged(source, item)
            _destination(target, destination_relative)
            observed = os.stat(temporary, follow_symlinks=False)
            if not stat.S_ISREG(observed.st_mode) or not os.path.samestat(observed, os.fstat(output.fileno())):
                raise ValueError(f'Staged metadata path changed before publication: {destination}')
            # Atomic publication cannot replace an existing target, even if it
            # was created after the last check. The verified handle stays open.
            os.link(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)


def run_metadata_compare(source: Path, target: Path, *, detail: bool = False,
                         execute: bool = False, progress=print) -> MetadataComparison:
    """Compare exact relative metadata paths; only publish absent target files."""
    source, target = _root(source), _root(target)
    if source.is_relative_to(target) or target.is_relative_to(source) or source.samefile(target):
        raise ValueError('Source and target metadata roots must be separate, non-overlapping directories')
    roots = [(root, (root.stat().st_dev, root.stat().st_ino)) for root in (source, target)]
    progress('Mode: EXECUTE — copy missing metadata files' if execute else
             'Mode: PREVIEW — no files will be copied (add --execute to copy missing files)')
    progress(f'Indexing metadata source: {source}')
    incoming = _scan(source)
    progress(f'Source media files found: {len(incoming)}')
    if not incoming:
        progress('No supported media files found in source. Check the source path and '
                 'whether its media directories contain files; ROMs and gamelists are excluded.')
    progress(f'Indexing metadata target: {target}')
    existing = _scan(target)
    progress(f'Target media files found: {len(existing)}')
    result = MetadataComparison(source, target)
    for relative, item in sorted(incoming.items()):
        if relative in existing:
            other = existing[relative]
            if item.size == other.size:
                item, other = _hash(source, item), _hash(target, other)
                if item.sha256 == other.sha256:
                    result.identical.append(relative)
                    continue
            result.different.append((item, other))
        else:
            try:
                _destination(target, relative)
            except (ValueError, FileExistsError) as exc:
                result.blocked.append((relative, str(exc)))
                continue
            result.missing.append(_hash(source, item))
    result.target_only = sorted(existing.keys() - incoming.keys())
    progress(f'Identical contents: {len(result.identical)}')
    progress(f'Different contents (kept): {len(result.different)}')
    progress(f'Missing from target: {len(result.missing)} ({sum(item.size for item in result.missing):,} bytes)')
    progress(f'Only in target (kept): {len(result.target_only)}')
    progress(f'Blocked paths: {len(result.blocked)}')
    for item, other in result.different:
        progress(f'  DIFFERENT {item.relative} ({item.size:,} vs {other.size:,} bytes); target kept')
    for relative, reason in result.blocked:
        progress(f'  BLOCKED {relative}: {reason}')
    if detail:
        for item in result.missing:
            progress(f'  MISSING {item.relative} ({item.size:,} bytes)')
        for relative in result.identical:
            progress(f'  IDENTICAL {relative}')
        for relative in result.target_only:
            progress(f'  TARGET ONLY {relative}')
    if execute:
        # Preflight every proposed copy before making the first target directory.
        for root, identity in roots:
            _root(root)
            if (root.stat().st_dev, root.stat().st_ino) != identity:
                raise ValueError(f'Metadata root changed before execution: {root}')
        for item in result.missing:
            _unchanged(source, item)
            _destination(target, item.relative)
        for item in result.missing:
            _copy_missing(source, target, item)
            result.copied.append(item.relative)
            progress(f'  COPIED {item.relative}')
        progress(f'Copied {len(result.copied)} missing metadata file(s).')
    return result
