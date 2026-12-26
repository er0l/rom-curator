"""Read-only local ROM/media coverage used by reporting and scrape planning."""

from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Callable
import xml.etree.ElementTree as ET

from core.gamelist import game_entries
from core.media import MediaIndex, MediaState, inspect_media, is_managed_media_path, media_root, path_key, read_gamelist, readonly_database, safe_path


@dataclass
class LocalGame:
    system: str
    title: str
    relative_path: str
    rom: Path
    root: Path
    xml_path: str
    parent: str
    existing: dict[str, str]
    media: dict[str, MediaState]
    collision: bool = False


def load_library(config: dict, mappings: dict, systems: list[str] | None,
                 types: list[str], *, rom_file: str | Path | None = None,
                 progress: Callable[[str], None] | None = None,
                 xml_roots: dict[Path, ET.Element] | None = None,
                 ) -> tuple[list[LocalGame], dict[Path, ET.Element]]:
    def report(message: str) -> None:
        if progress is not None:
            progress(message)

    paths = config["paths"]
    roms = Path(paths["roms"]).expanduser()
    report(f"Checking ROM root: {roms}")
    if not roms.is_dir():
        raise FileNotFoundError("ROM root unavailable; check the NAS mount")
    target = None
    if rom_file is not None:
        requested = Path(rom_file).expanduser()
        if requested.is_absolute():
            try:
                requested = requested.relative_to(roms.absolute())
            except ValueError:
                raise ValueError("--rom must be inside the configured ROM root") from None
        target = safe_path(roms, str(requested))
        if not target.is_file():
            raise ValueError("--rom must identify an existing ROM file")
    selected = set(systems or mappings)
    unknown = selected - mappings.keys()
    if unknown:
        raise ValueError(f"Unknown canonical systems: {', '.join(sorted(unknown))}")
    selected_roots = {media_root(str(mappings[system]["nas"])) for system in selected}
    report("Reading local inventory...")
    with closing(readonly_database(Path(paths["database"]).expanduser())) as db:
        rows = db.execute("SELECT system, title, relative_path FROM roms ORDER BY relative_path").fetchall()
    if target is not None:
        relative = target.relative_to(roms).as_posix()
        matches = [row for row in rows if row["relative_path"] == relative and row["system"] in selected]
        if len(matches) != 1:
            raise ValueError("--rom must match exactly one inventoried ROM in the selected systems; run inventory first")
        selected_roots = {media_root(str(mappings[matches[0]["system"]]["nas"]))}
    rows = [row for row in rows if row["system"] in mappings
            and media_root(str(mappings[row["system"]]["nas"])) in selected_roots]
    if any(row['system'] == 'scummvm' for row in rows):
        from core.scummvm import launcher_games
        nas = Path(str(mappings['scummvm']['nas']))
        launchers = launcher_games(safe_path(roms, nas.as_posix()), progress=report)
        rows = [dict(row, title=launchers[Path(row['relative_path']).relative_to(nas).as_posix()].title)
                if row['system'] == 'scummvm' else row
                for row in rows if row['system'] != 'scummvm'
                or (Path(row['relative_path']).is_relative_to(nas)
                    and Path(row['relative_path']).relative_to(nas).as_posix() in launchers)]
    report(f"Checking {len(rows)} inventory entries for media ownership in: {', '.join(sorted(selected_roots))}")
    games = []
    roots = {}
    indices = {}
    entries = {}
    title_counts = Counter()
    identities = Counter()
    stem_owners = Counter()
    # Include all local owners in collision checks even for a subset request.
    last_update = monotonic()
    for number, row in enumerate(rows, 1):
        if monotonic() - last_update >= 2:
            report(f"Checking ROM files: {number}/{len(rows)}")
            last_update = monotonic()
        system = row["system"]
        if system not in mappings:
            continue
        nas = str(mappings[system]["nas"])
        if media_root(nas) not in selected_roots:
            continue
        root = safe_path(roms, media_root(nas))
        rom = safe_path(roms, str(row["relative_path"]))
        if is_managed_media_path(rom.relative_to(roms / nas)):
            continue
        if not rom.is_file():
            continue
        xml_path = "./" + rom.relative_to(root).as_posix()
        parent = Path(xml_path).parent.as_posix()
        parent = "" if parent == "." else parent
        title = str(row["title"] or rom.stem)
        title_counts[(root, title.casefold())] += 1
        identities[(root, parent.casefold(), rom.stem.casefold())] += 1
        stem_owners[(root, rom.stem.casefold())] += 1
        games.append(LocalGame(system, title, str(row["relative_path"]), rom, root,
                               xml_path, parent, {}, {}))
    if target is not None:
        matches = [game for game in games if game.system in selected and game.rom == target]
        if len(matches) != 1:
            raise ValueError("--rom must match exactly one inventoried ROM in the selected systems; run inventory first")
    result = []
    for game in games:
        if game.system not in selected:
            continue
        if target is not None and game.rom != target:
            continue
        if game.root not in roots:
            report(f"Reading gamelist and checking media folders: {game.root}")
            roots[game.root] = xml_roots[game.root] if xml_roots is not None and game.root in xml_roots else read_gamelist(game.root / "gamelist.xml")
            entries[game.root] = game_entries(roots[game.root], path_root=game.root)
            indices[game.root] = MediaIndex(game.root)
        existing = entries[game.root].get(path_key(game.xml_path))
        if existing is not None:
            game.existing = {str(child.tag): child.text for child in existing if child.text}
        game.collision = identities[(game.root, game.parent.casefold(), game.rom.stem.casefold())] > 1
        for kind in types:
            state = inspect_media(indices[game.root], game.rom.stem, game.title, kind,
                                  parent=game.parent, existing=game.existing.get(kind),
                                  allow_title=title_counts[(game.root, game.title.casefold())] == 1,
                                  allow_recursive=stem_owners[(game.root, game.rom.stem.casefold())] == 1)
            if game.collision and state.status != "linked":
                state = MediaState("ambiguous", broken_reference=state.broken_reference)
            game.media[kind] = state
        result.append(game)
    return result, roots
