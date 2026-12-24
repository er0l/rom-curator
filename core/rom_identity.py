"""Conservative identities for files, disc sets and complete game directories.

Generic files are compared byte for byte, without executing launchers or trying
to equate different archive/image formats. Disc descriptors include their local
dependencies; directories include every file. Cached hashes cover regular files
only, so the complete dependency list is always observed again.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
from time import monotonic

from core.media import safe_path

RAW_VERSION = 'rom-file-sha256-v1'
DESCRIPTORS = {'.cue', '.gdi', '.m3u', '.m3u8', '.ccd'}
LAUNCHERS = {'.sh', '.bat', '.cmd', '.desktop', '.lnk', '.scummvm', '.svm'}
MAX_DESCRIPTOR_BYTES = 4 * 1024 * 1024
MAX_COMPONENTS = 100000


def file_signature(path: Path) -> list[int]:
    observed = path.lstat()
    if not stat.S_ISREG(observed.st_mode):
        raise ValueError(f'Expected a regular non-symlink ROM component: {path}')
    return [observed.st_dev, observed.st_size, observed.st_mtime_ns,
            observed.st_ctime_ns, observed.st_ino]


def _references(path: Path) -> list[str]:
    if path.suffix.lower() not in DESCRIPTORS:
        return []
    if path.stat().st_size > MAX_DESCRIPTOR_BYTES:
        raise ValueError(f'Disc descriptor exceeds 4 MiB: {path}')
    text = path.read_text(encoding='utf-8-sig')
    references = []
    suffix = path.suffix.lower()
    if suffix == '.cue':
        for line in text.splitlines():
            if re.match(r'^\s*FILE\s+', line, re.I):
                match = re.match(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))\s+\S+\s*$', line, re.I)
                if not match:
                    raise ValueError(f'Cannot parse CUE FILE reference: {path}')
                references.append(match[1] or match[2])
    elif suffix in ('.m3u', '.m3u8'):
        references = [line.strip() for line in text.splitlines()
                      if line.strip() and not line.lstrip().startswith('#')]
    elif suffix == '.gdi':
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines or not lines[0].isdigit() or len(lines) != int(lines[0]) + 1:
            raise ValueError(f'Invalid GDI track list: {path}')
        for line in lines[1:]:
            fields = shlex.split(line)
            if len(fields) != 6:
                raise ValueError(f'Cannot parse GDI track: {path}')
            references.append(fields[4])
    elif suffix == '.ccd':
        references = [path.with_suffix('.img').name]
        if path.with_suffix('.sub').exists():
            references.append(path.with_suffix('.sub').name)
    if suffix != '.ccd' and not references:
        raise ValueError(f'Disc descriptor has no track/disc references: {path}')
    return references


def components(path: Path, root: Path) -> list[tuple[str, Path]]:
    """Enumerate a bounded, nonescaping game tree or descriptor dependency set."""
    safe_path(root, path.relative_to(root).as_posix())
    if path.is_dir():
        result = {}
        for directory, dirs, files in os.walk(path, followlinks=False):
            for name in dirs + files:
                current = safe_path(root, (Path(directory) / name).relative_to(root).as_posix())
                if not current.is_dir():
                    file_signature(current)
                    result[current.relative_to(path).as_posix()] = current
                    if current.suffix.lower() in DESCRIPTORS:
                        for _, dependency in components(current, root):
                            result[os.path.relpath(dependency, path)] = dependency
                    if len(result) > MAX_COMPONENTS:
                        raise ValueError('Game directory exceeds component limit')
        if not result:
            raise ValueError(f'Game directory has no files: {path}')
        return sorted(result.items())
    if path.suffix.lower() in LAUNCHERS:
        raise ValueError(f'Launcher dependencies cannot be inferred safely; use a complete game-directory XML entry: {path}')
    pending = [path]
    found = {}
    while pending:
        current = pending.pop()
        key = current.relative_to(root).as_posix()
        if key in found:
            continue
        safe_path(root, key)
        file_signature(current)
        found[key] = current
        if len(found) > MAX_COMPONENTS:
            raise ValueError('Disc set exceeds component limit')
        for value in _references(current):
            # Relative parents are valid for disc sets, but must stay inside the
            # system root. Inspect every original component before normalizing.
            value = value.replace('\\', '/')
            if Path(value).is_absolute() or ':' in value:
                raise ValueError(f'External disc reference is not managed: {value}')
            candidate = current.parent / value
            cursor = current.parent
            for part in Path(value).parts:
                cursor = cursor / part
                if cursor.is_symlink():
                    raise ValueError(f'Symlink disc reference: {value}')
            normalized = Path(os.path.abspath(candidate))
            try:
                relative = normalized.relative_to(root)
            except ValueError as exc:
                raise ValueError(f'Disc reference escapes system root: {value}') from exc
            pending.append(safe_path(root, relative.as_posix()))
    if len(found) == 1 and path.suffix.lower() not in DESCRIPTORS:
        return [('', path)]
    # Paths relative to the launcher's directory preserve disc-set structure.
    return sorted((os.path.relpath(p, path.parent), p) for p in found.values())


def observation(path: Path, root: Path) -> list:
    return [[key, file_signature(p)] for key, p in components(path, root)]


def game_digest(path: Path, root: Path, *, cache=None, progress=print) -> str:
    before = observation(path, root)
    last_update = monotonic()

    def raw_digest(file: Path) -> str:
        nonlocal last_update
        result = hashlib.sha256()
        total = 0
        with file.open('rb') as handle:
            while chunk := handle.read(4 * 1024 * 1024):
                result.update(chunk)
                total += len(chunk)
                if monotonic() - last_update >= 3:
                    progress(f'Hashing {file.name}: {total / (1024 * 1024):.0f} MiB', flush=True)
                    last_update = monotonic()
        if not total and not path.is_dir():
            raise ValueError(f'Empty ROM component: {file}')
        return result.hexdigest()

    manifest = []
    for key, file in components(path, root):
        value = cache.digest(file, raw_digest, version=RAW_VERSION) if cache else raw_digest(file)
        manifest.append([key, value])
    if before != observation(path, root):
        raise ValueError(f'ROM components changed during verification: {path}')
    if len(manifest) == 1 and manifest[0][0] == '':
        return manifest[0][1]
    return hashlib.sha256(json.dumps(manifest, separators=(',', ':')).encode()).hexdigest()
