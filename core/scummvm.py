"""Select ScummVM games from a canonical manifest or top-level launchers."""

from dataclasses import dataclass
from pathlib import Path
import hashlib
import json
import os
import stat
from typing import Callable

from core.media import safe_path


LAUNCHER_EXTENSIONS = frozenset({'.svm', '.scummvm'})
MAX_LAUNCHER_BYTES = 4096


@dataclass(frozen=True)
class ScummvmGame:
    launcher: Path
    title: str
    folder: Path | None


def is_launcher(relative: str) -> bool:
    path = Path(relative)
    return (not path.is_absolute() and len(path.parts) == 1
            and not path.name.startswith('.') and path.suffix.casefold() in LAUNCHER_EXTENSIONS)


def launcher_games(root: Path, *, progress: Callable[[str], None] | None = None) -> dict[str, ScummvmGame]:
    """Read small UTF-8 launcher files; resolve only safe, existing folders.

    Some collections store descriptions or engine IDs instead of folder paths.
    Those use an exact same-stem folder when available. Unresolved launchers
    remain games, with a warning; no fuzzy folder matching is attempted.
    """
    result = {}
    manifest_path = safe_path(root, '.curator-scummvm.json')
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        if manifest.get('schema') != 'scummvm-consolidation-v1':
            raise ValueError('Unsupported ScummVM launcher manifest')
        for row in manifest['games']:
            relative = row['launcher']
            path = safe_path(root, relative)
            if path.suffix.casefold() not in LAUNCHER_EXTENSIONS or relative in result:
                raise ValueError('Invalid/duplicate ScummVM manifest launcher')
            if path.stat().st_size > MAX_LAUNCHER_BYTES or hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
                raise ValueError(f'ScummVM manifest launcher changed: {path}')
            folder = safe_path(root, row['folder']) if row.get('folder') else None
            if folder is not None and not folder.is_dir():
                raise ValueError(f'ScummVM manifest game folder missing: {folder}')
            if row.get('unverified') and progress:
                progress(f'WARNING ScummVM {relative}: legacy launcher retained for review')
            result[relative] = ScummvmGame(path, row['title'], folder)
        if progress:
            progress(f'ScummVM manifest: {len(result)} launcher games')
        return result
    for path in sorted(root.iterdir()):
        if not is_launcher(path.name):
            continue
        safe_path(root, path.name)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as handle:
            observed = os.fstat(handle.fileno())
            if not stat.S_ISREG(observed.st_mode) or observed.st_size > MAX_LAUNCHER_BYTES:
                raise ValueError(f'Invalid ScummVM launcher (expected a small text file): {path}')
            data = handle.read(MAX_LAUNCHER_BYTES + 1)
        try:
            text = data.decode('utf-8-sig').strip()
        except UnicodeDecodeError:
            raise ValueError(f'ScummVM launcher must contain UTF-8 text: {path}') from None
        if not text or len(data) > MAX_LAUNCHER_BYTES or len(text.splitlines()) != 1 or '\0' in text:
            raise ValueError(f'ScummVM launcher must contain one non-empty line: {path}')
        if '\\' in text:
            raise ValueError(f'Unsafe ScummVM folder reference in {path}')
        candidate = safe_path(root, text)
        folder = candidate if candidate != root and candidate.is_dir() else None
        if folder is None:
            fallback = safe_path(root, path.stem)
            if fallback.is_dir():
                folder = fallback
        engine_id = path.suffix.casefold() == '.scummvm' and ':' in text
        if folder is not None and (folder == candidate or text == path.stem or engine_id):
            title = folder.name
        else:
            title = path.stem if engine_id else text
        if folder is None and progress:
            progress(f'WARNING ScummVM {path.name}: game folder unresolved; launcher retained for review')
        result[path.name] = ScummvmGame(path, title, folder)
    if not result:
        raise ValueError(f'No top-level .svm or .scummvm launchers found in {root}; game data files are not game entries')
    if progress:
        progress(f'ScummVM: {len(result)} launcher games; {sum(game.folder is None for game in result.values())} unresolved folders')
    return result
