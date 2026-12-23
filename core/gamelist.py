"""Lossless entry merging and atomic, backed-up gamelist writes."""

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import os
import tempfile
import xml.etree.ElementTree as ET

from core.media import path_key, read_gamelist, safe_path


def game_entries(root: ET.Element, *, path_root: Path | None = None) -> dict[str, ET.Element]:
    entries = {}
    for game in root.findall("game"):
        value = game.findtext("path")
        if value:
            key = path_key(value, path_root)
            if key in entries:
                raise ValueError(f"Duplicate game path in gamelist: {value}")
            entries[key] = game
    return entries


def merge_game(root: ET.Element, path: str, fields: dict[str, str | None],
               *, media_fields: frozenset[str] = frozenset(),
               entries: dict[str, ET.Element] | None = None) -> ET.Element:
    """Fill missing text, update resolved media, preserve all other XML data."""
    if entries is None:
        entries = game_entries(root)
    key = path_key(path)
    game = entries.get(key)
    if game is None:
        game = ET.SubElement(root, "game")
        ET.SubElement(game, "path").text = path
        entries[key] = game
    for tag, value in fields.items():
        if not value:
            continue
        element = game.find(tag)
        if element is None:
            ET.SubElement(game, tag).text = value
        elif not (element.text or "").strip() or tag in media_fields:
            element.text = value
    return game


def write_gamelist(path: Path, root: ET.Element, *, expected: ET.Element | None = None) -> bool:
    """Write only semantic changes; retain the previous file in a unique backup."""
    if path.is_symlink():
        raise ValueError("Refusing to replace a symlink gamelist")
    before = read_gamelist(path)
    # Whitespace-only indentation must not cause changes on every run.
    def canonical(element: ET.Element) -> bytes:
        copy = deepcopy(element)
        for child in copy.iter():
            if child.text is not None and not child.text.strip():
                child.text = None
            if child.tail is not None and not child.tail.strip():
                child.tail = None
        return ET.tostring(copy, encoding="utf-8")
    if expected is not None and canonical(before) != canonical(expected):
        raise ValueError(f"Gamelist changed during this run; refusing to overwrite {path}")
    if path.exists() and canonical(before) == canonical(root):
        return False
    rendered = deepcopy(root)
    ET.indent(rendered, space="  ")
    contents = ET.tostring(rendered, encoding="utf-8", xml_declaration=True) + b"\n"
    ET.fromstring(contents)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".gamelist-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(contents)
            handle.flush()
            os.fsync(handle.fileno())
        if path.exists():
            os.chmod(temporary, path.stat().st_mode & 0o777)
            backup_dir = safe_path(path.parent, ".curator-backups")
            backup_dir.mkdir(exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            with (backup_dir / f"gamelist-{stamp}.xml").open("xb") as backup:
                backup.write(path.read_bytes())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True
