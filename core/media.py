"""Shared local media layouts and lookup for audit, scraping and gamelists."""

from __future__ import annotations

from pathlib import Path
import os
from dataclasses import dataclass
import sqlite3
import json
import xml.etree.ElementTree as ET

class MediaIndex:
    """Lazy, case-insensitive filename index for a system's media subfolders.

    On the first lookup in a given subfolder we scan the directory once and
    build a ``{lower_name: actual_Path}`` map.  Subsequent lookups are O(1).
    This also avoids one ``path.exists()`` call per (ROM × media field × ext)
    combination, which matters on network-attached storage.
    """

    def __init__(self, system_dir: Path) -> None:
        self._system_dir = system_dir
        self._cache: dict[str, dict[str, list[Path]]] = {}
        self._recursive_cache: dict[str, dict[str, list[Path]]] = {}

    def _index(self, subfolder: str) -> dict[str, list[Path]]:
        if subfolder not in self._cache:
            d = safe_path(self._system_dir, subfolder)
            if d.is_dir():
                self._cache[subfolder] = {}
                with os.scandir(d) as files:
                    for f in files:
                        if f.is_file(follow_symlinks=False):
                            self._cache[subfolder].setdefault(f.name.casefold(), []).append(Path(f.path))
            else:
                self._cache[subfolder] = {}
        return self._cache[subfolder]

    def find(self, subfolder: str, base: str, exts: tuple[str, ...]) -> tuple[str, str] | None:
        """Return ``(subfolder, actual_filename)`` or ``None``.

        Tries each extension in *exts* against the case-insensitive index.
        Returns the *actual* filename on disk (preserving its original casing)
        so callers can write the correct path into gamelist.xml.
        """
        idx = self._index(subfolder)
        for ext in exts:
            key = (base + ext).casefold()
            actual = idx.get(key, [])
            if len(actual) > 1:
                raise ValueError(f"Ambiguous media casing in {subfolder}: {base}{ext}")
            if actual:
                return subfolder, actual[0].name
        return None

    def find_recursive(self, subfolder: str, base: str, exts: tuple[str, ...]) -> str | None:
        """Find an unambiguous asset in scraper subdirectories, without symlinks."""
        if subfolder not in self._recursive_cache:
            index: dict[str, list[Path]] = {}
            directory = safe_path(self._system_dir, subfolder)
            pending = [directory] if directory.is_dir() else []
            while pending:
                with os.scandir(pending.pop()) as entries:
                    for entry in entries:
                        if entry.name.startswith("."):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            index.setdefault(entry.name.casefold(), []).append(Path(entry.path))
            self._recursive_cache[subfolder] = index
        index = self._recursive_cache[subfolder]
        for ext in exts:
            matches = index.get((base + ext).casefold(), [])
            if len(matches) > 1:
                raise ValueError(f"Ambiguous media in {subfolder} subdirectories: {base}{ext}")
            if matches:
                return "./" + matches[0].relative_to(self._system_dir).as_posix()
        return None


# ---------------------------------------------------------------------------
# Media layout
# ---------------------------------------------------------------------------

_IMAGE_EXTS = (".png", ".jpg", ".jpeg")
_VIDEO_EXTS = (".mp4", ".avi", ".mkv")

# Each entry: (gamelist_field, [(subfolder, name_template, extensions)])
# name_template uses {title} or {stem} as placeholder.
# Priority: first match wins.
MEDIA_FIELDS: list[tuple[str, list[tuple[str, str, tuple[str, ...]]]]] = [
    ("image", [
        ("images",      "{stem}-image",     _IMAGE_EXTS),
        ("images",      "{stem}",           _IMAGE_EXTS),
        ("images",      "{title}-image",    _IMAGE_EXTS),   # Batocera/Skyscraper suffix
        ("images",      "{title}",          _IMAGE_EXTS),   # plain title (fetch-media / ROMM fs_stem)
        ("images",      "{stem}",           _IMAGE_EXTS),   # plain stem in images/
        ("boxart",      "{stem}",           _IMAGE_EXTS),
        ("mixart",      "{stem}",           _IMAGE_EXTS),
    ]),
    ("thumbnail", [
        ("images",      "{stem}-thumb",     _IMAGE_EXTS),
        ("images",      "{title}-thumb",    _IMAGE_EXTS),
    ]),
    ("marquee", [
        ("images",      "{stem}-marquee",   _IMAGE_EXTS),
        ("images",      "{title}-marquee",  _IMAGE_EXTS),   # Batocera/Skyscraper suffix
        ("wheel",       "{stem}",           _IMAGE_EXTS),
        ("marquee",     "{stem}",           _IMAGE_EXTS),
        ("logos",       "{stem}",           _IMAGE_EXTS),
    ]),
    ("video", [
        ("videos",      "{stem}-video",     _VIDEO_EXTS),
        ("videos",      "{title}-video",    _VIDEO_EXTS),   # Batocera/Skyscraper suffix
        ("videos",      "{stem}",           _VIDEO_EXTS),   # plain stem in videos/
        ("snap",        "{stem}",           _VIDEO_EXTS),
    ]),
    ("screenshot", [
        ("screenshots", "{stem}",           _IMAGE_EXTS),
    ]),
    ("fanart", [
        ("images",      "{stem}-fanart",    _IMAGE_EXTS),
        ("images",      "{title}-fanart",   _IMAGE_EXTS),   # post-normalize Batocera style
        ("fanarts",     "{stem}",           _IMAGE_EXTS),   # plain-stem legacy
        ("flyer",       "{stem}",           _IMAGE_EXTS),   # plain-stem legacy
    ]),
    ("manual", [
        ("manuals", "{stem}-manual", (".pdf",)),
        ("manuals", "{stem}", (".pdf",)),
        ("manuals", "{title}-manual", (".pdf",)),
        ("manuals", "{title}", (".pdf",)),
        ("pdfs", "{stem}-manual", (".pdf",)),
    ]),
]


MEDIA_FOLDERS = frozenset(folder for _, candidates in MEDIA_FIELDS for folder, _, _ in candidates) | {
    "media", "cartart", "backcovers", "marquees", ".curator-backups",
}


def is_managed_media_path(relative: Path) -> bool:
    """Reserved media directories must never become independent game entries."""
    return len(relative.parts) > 1 and relative.parts[0] in MEDIA_FOLDERS


def find_media(index: MediaIndex, stem: str, title: str, field: str,
               *, parent: str = "", allow_title: bool = True,
               allow_recursive: bool = False) -> str | None:
    """Resolve both existing layouts and nested full-stem assets."""
    for fld, candidates in MEDIA_FIELDS:
        if fld != field:
            continue
        for by_title in (False, True):
            if by_title and not allow_title:
                continue
            choices = [candidate for candidate in candidates if ("{title}" in candidate[1]) == by_title]
            for subfolder, template, exts in choices:
                base = template.replace("{title}", title).replace("{stem}", stem)
                for folder in ([f"{subfolder}/{parent}", subfolder] if parent else [subfolder]):
                    hit = index.find(folder, base, exts)
                    if hit:
                        return f"./{hit[0]}/{hit[1]}"
            if allow_recursive:
                for subfolder, template, exts in choices:
                    base = template.replace("{title}", title).replace("{stem}", stem)
                    hit = index.find_recursive(subfolder, base, exts)
                    if hit:
                        return hit
    return None


def read_gamelist(path: Path) -> ET.Element:
    """Refuse to overwrite XML that could not be read completely."""
    if not path.exists():
        return ET.Element("gameList")
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    root = ET.parse(path, parser=parser).getroot()
    if root.tag != "gameList":
        raise ValueError(f"Expected <gameList> in {path}")
    return root


def path_key(value: str, root: Path | None = None) -> str:
    """Normalize equivalent local XML paths without discarding parent components."""
    path = Path(value)
    if root is not None and path.is_absolute():
        try:
            path = path.relative_to(root.absolute())
        except ValueError:
            pass
    return path.as_posix().removeprefix("./")


def safe_path(root: Path, relative: str) -> Path:
    """Resolve archive-owned paths without following symlinks or parent escapes."""
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Path is outside the configured root")
    current = root
    if root.is_symlink():
        raise ValueError("Root is a symlink")
    for part in path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Symlink paths are not managed")
    return current


def media_root(nas: str) -> str:
    return nas.rsplit("/", 1)[0] if "/" in nas else nas


def readonly_database(path: Path) -> sqlite3.Connection:
    """Open an existing inventory without creating or migrating any database."""
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def cached_metadata(connection: sqlite3.Connection, system: str, relative: str, rom: Path) -> dict[str, str]:
    """Use cached text only while it still describes this local ROM fingerprint."""
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scrape_results'").fetchone():
        return {}
    row = connection.execute("SELECT fingerprint,metadata_json FROM scrape_results WHERE system=? AND relative_path=?",
                             (system, relative)).fetchone()
    if row is None:
        return {}
    identity = json.loads(row["fingerprint"])
    stat = rom.stat()
    if identity[:2] != [stat.st_size, stat.st_mtime_ns]:
        return {}
    return json.loads(row["metadata_json"])


@dataclass
class MediaState:
    status: str
    path: str | None = None
    broken_reference: str | None = None


def valid_media(path: Path, kind: str) -> bool:
    """Check signatures, catching empty files and provider HTML/error payloads."""
    with path.open("rb") as handle:
        header = handle.read(32)
    if len(header) < 16:
        return False
    if kind == "manual":
        return path.suffix.lower() == ".pdf" and header.startswith(b"%PDF-")
    if kind == "video":
        return ((path.suffix.lower() == ".mp4" and header[4:8] == b"ftyp")
                or (path.suffix.lower() == ".mkv" and header.startswith(b"\x1aE\xdf\xa3"))
                or (path.suffix.lower() == ".avi" and header.startswith(b"RIFF") and header[8:12] == b"AVI "))
    return ((path.suffix.lower() == ".png" and header.startswith(b"\x89PNG\r\n\x1a\n"))
            or (path.suffix.lower() in (".jpg", ".jpeg") and header.startswith(b"\xff\xd8\xff")))


def inspect_media(index: MediaIndex, stem: str, title: str, field: str,
                  *, parent: str = "", existing: str | None = None,
                  allow_title: bool = True, allow_recursive: bool = False) -> MediaState:
    """Prefer valid explicit references; report rather than erase broken ones."""
    broken = None
    if existing:
        try:
            path = safe_path(index._system_dir, path_key(existing, index._system_dir))
            if path.is_file():
                relative = "./" + path.relative_to(index._system_dir).as_posix()
                return MediaState("linked" if valid_media(path, field) else "invalid", relative)
        except ValueError:
            pass
        broken = existing
    try:
        path = find_media(index, stem, title, field, parent=parent, allow_title=allow_title,
                          allow_recursive=allow_recursive)
    except ValueError:
        return MediaState("ambiguous", broken_reference=broken)
    if path and not valid_media(safe_path(index._system_dir, path), field):
        return MediaState("invalid", path, broken)
    return MediaState("unlinked" if path else "missing", path, broken)
