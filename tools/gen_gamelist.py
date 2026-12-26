"""Generate gamelist.xml for EmulationStation-compatible frontends.

For each system, queries the ROM inventory database, resolves media assets
from the system's subfolders, and writes (or merges into) a gamelist.xml.

Two media naming conventions are supported automatically:

  Scraper-suffix style (Batocera / Skyscraper):
    images/{title}-image.png          → <image>
    images/{title}-thumb.png          → <thumbnail>
    images/{title}-marquee.png        → <marquee>
    videos/{title}-video.mp4          → <video>

  Full-stem style (ScreenScraper / RetroPie):
    boxart/{filename_stem}.png        → <image>
    wheel/{filename_stem}.png         → <marquee>
    snap/{filename_stem}.mp4          → <video>
    screenshots/{filename_stem}.png   → <screenshot>
    cartart/{filename_stem}.png       → (no standard gamelist field — skipped)
    fanarts/{filename_stem}.png       → <fanart>  (ES-DE extension)
    backcovers/{filename_stem}.png    → (skipped)

Merging behaviour:
  Existing XML is parsed first. Text, custom fields, attributes, folders and
  unrelated entries are preserved. Missing fields and validated local media
  paths are filled safely.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from copy import deepcopy
from collections import Counter
from pathlib import Path
from time import monotonic
from typing import Callable

from core.media import cached_metadata, is_managed_media_path, read_gamelist, readonly_database, inspect_media, path_key, safe_path
from core.gamelist import game_entries, merge_game, write_gamelist
from core.dates import gamelist_year


from core.media import MediaIndex as _MediaIndex, MEDIA_FIELDS as _MEDIA_FIELDS, find_media as _find_media

# ---------------------------------------------------------------------------
# Existing gamelist.xml parsing
# ---------------------------------------------------------------------------

def _parse_existing(gamelist_path: Path, root: ET.Element | None = None) -> dict[str, dict[str, str]]:
    """Return {path_value: {field: text}} from an existing gamelist.xml."""
    if root is None:
        root = read_gamelist(gamelist_path)
    result: dict[str, dict[str, str]] = {}
    for game in root.findall("game"):
        path_el = game.find("path")
        if path_el is None or not path_el.text:
            continue
        fields: dict[str, str] = {}
        for child in game:
            if child.tag != "path" and child.text:
                fields[child.tag] = child.text
        result[path_key(path_el.text, gamelist_path.parent)] = fields
    return result


# ---------------------------------------------------------------------------
# Metadata helpers
# ---------------------------------------------------------------------------

def _rating_str(value) -> str | None:
    """Convert 0–100 ROMM/IGDB score to '0.00'–'1.00' gamelist rating."""
    try:
        f = float(value)
        return f"{f / 100:.2f}"
    except (TypeError, ValueError):
        return None


def _releasedate_str(year) -> str | None:
    return gamelist_year(year)


def _first(semicolon_str: str | None) -> str | None:
    if not semicolon_str:
        return None
    return semicolon_str.split(";")[0].strip() or None


def _players_str(value) -> str | None:
    """Convert ROMM player_count to a gamelist players string.

    Handles integers, range strings like '1-2', and nulls.
    """
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() in ("null", "none", "0", ""):
        return None
    # Already a range string (e.g. '1-2') — use as-is.
    if "-" in s:
        return s
    # Try integer
    try:
        n = int(s)
        return str(n) if n > 0 else None
    except ValueError:
        return s or None


# ---------------------------------------------------------------------------
# XML building
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Core generator
# ---------------------------------------------------------------------------

def generate_gamelist(
    system: str,
    roms_root: Path,
    database_path: Path,
    nas_folder: str | None = None,
    *,
    media_dir: Path | None = None,
    gamelist_dir: Path | None = None,
    rom_path_prefix: str = "",
    romm_system: str | None = None,
    dry_run: bool = False,
    progress: Callable[[str], None] | None = None,
    rendered: Callable[[ET.Element], None] | None = None,
    base_root: ET.Element | None = None,
) -> dict[str, int]:
    """Generate or update gamelist.xml for *system*.

    Returns a stats dict with keys: total, with_image, with_video,
    with_metadata, skipped_missing, written.

    For subpath systems (e.g. nas_folder='arcade/mame2003-plus'):
    - *media_dir* is the parent folder where images/ and videos/ live
    - *gamelist_dir* is where gamelist.xml is written (same parent)
    - *rom_path_prefix* is prepended to filenames in <path> (e.g. 'mame2003-plus/')

    *romm_system* is the canonical system name used in romm_roms for this
    system's ROMs.  For subpath systems like mame2003-plus it differs from
    *system* (e.g. romm_system='arcade') because ROMM stores all arcade
    variants under the arcade platform.  Defaults to *system*.
    """
    stats: dict[str, int] = {
        "total": 0, "with_image": 0, "with_video": 0,
        "with_metadata": 0, "skipped_missing": 0, "written": 0,
    }
    started = monotonic()

    def report(message: str) -> None:
        if progress is not None:
            progress(f"{system}: {message} ({monotonic() - started:.1f}s elapsed)")

    # Determine the NAS system folder (where ROM files live).
    folder_name = nas_folder or system
    report("checking system folder")
    system_dir = safe_path(roms_root, folder_name)
    if not system_dir.is_dir():
        raise FileNotFoundError(f"System folder not found: {system_dir}")

    # Media and gamelist may live in a parent folder for subpath systems.
    _media_dir    = media_dir    or system_dir
    _gamelist_dir = gamelist_dir or system_dir

    # Build a case-insensitive media index once per system.  This avoids
    # one path.exists() call per (ROM × field × extension) combination and
    # handles scrapers that use different capitalisation from the ROM filenames.
    media_index = _MediaIndex(_media_dir)

    gamelist_path = _gamelist_dir / "gamelist.xml"
    report(f"reading {gamelist_path}")
    existing_root = deepcopy(base_root) if base_root is not None else read_gamelist(gamelist_path)
    scummvm_games = None
    if system == 'scummvm':
        from core.scummvm import launcher_games
        scummvm_games = launcher_games(system_dir, progress=report)
    game_entries(existing_root, path_root=_gamelist_dir)  # Refuse ambiguous duplicate paths before writing.
    existing = _parse_existing(gamelist_path, existing_root)

    from contextlib import closing
    report("loading inventory and cached ROMM/MAME metadata")
    with closing(readonly_database(database_path)) as db:
        db.create_function("file_stem", 1, lambda value: Path(value).stem)
        last_query_update = monotonic()

        def query_progress() -> int:
            nonlocal last_query_update
            if monotonic() - last_query_update >= 2:
                report("loading metadata; database query still running")
                last_query_update = monotonic()
            return 0

        if progress is not None:
            db.set_progress_handler(query_progress, 10000)

        # Fetch all ROMs for this system with ROMM and MAME metadata.
        # romm_roms.canonical_system may differ from r.system for subpath
        # systems (e.g. mame2003-plus ROMs are stored under canonical='arcade'
        # in ROMM).  We pass romm_system as a second binding so the JOIN
        # matches either the direct system name or its ROMM parent.
        _romm_system = romm_system or system
        rows = db.execute(
            """
            SELECT
                r.filename,
                r.title,
                r.relative_path,
                rr.name          AS romm_name,
                rr.total_rating,
                rr.year          AS romm_year,
                rr.genres,
                rr.player_count,
                rr.summary       AS romm_summary,
                rr.developer     AS romm_developer,
                rr.publisher     AS romm_publisher,
                mm.description   AS mame_desc,
                mm.manufacturer  AS mame_manufacturer,
                mm.year          AS mame_year
            FROM roms r
            LEFT JOIN romm_roms rr ON rr.romm_id = COALESCE(
                (SELECT MIN(x.romm_id) FROM romm_roms x
                 WHERE x.canonical_system IN (r.system, ?)
                   AND x.fs_name = r.filename),
                (SELECT MIN(x.romm_id) FROM romm_roms x
                 WHERE x.canonical_system IN (r.system, ?)
                   AND x.fs_stem = file_stem(r.filename)),
                (SELECT MIN(x.romm_id) FROM romm_roms x
                 WHERE x.canonical_system IN (r.system, ?)
                   AND x.fs_stem = r.title))
            LEFT JOIN mame_machines mm
                ON mm.name = r.title AND r.system IN ('arcade','mame2003-plus')
            WHERE r.system = ?
              AND (? != 'scummvm' OR LOWER(r.filename) LIKE '%.svm' OR LOWER(r.filename) LIKE '%.scummvm')
            ORDER BY r.title, r.filename
            """,
            (_romm_system, _romm_system, _romm_system, system, system),
        ).fetchall()
        if scummvm_games is not None:
            rows = [dict(row, title=scummvm_games[Path(row['relative_path']).relative_to(folder_name).as_posix()].title)
                    for row in rows if Path(row['relative_path']).is_relative_to(folder_name)
                    and Path(row['relative_path']).relative_to(folder_name).as_posix() in scummvm_games]
        report(f"loaded {len(rows)} ROMs; checking shared media ownership")
        prefix = _media_dir.relative_to(roms_root).as_posix() + "/"
        owners = [r for r in db.execute("SELECT title,filename,relative_path FROM roms WHERE relative_path LIKE ?", (prefix + "%",))
                  if str(r["relative_path"]).startswith(prefix)]
        if scummvm_games is not None:
            owners = rows
        title_counts = Counter(str(r["title"]).casefold() for r in owners)
        stem_counts = Counter((str(Path(r["relative_path"]).parent), Path(r["filename"]).stem.casefold()) for r in owners)
        stem_owners = Counter(Path(r["filename"]).stem.casefold() for r in owners)
        # Most ROMM users have no direct ScreenScraper cache. Avoid a file stat
        # and repeated schema/metadata queries for every ROM in that case.
        scraped_paths = set()
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scrape_results'").fetchone():
            scraped_paths = {r[0] for r in db.execute("SELECT relative_path FROM scrape_results WHERE system=?", (system,))}
        scraped = {}
        if scraped_paths:
            report("reading cached direct-provider metadata")
            for row in rows:
                relative = str(row["relative_path"])
                if relative in scraped_paths:
                    rom = safe_path(roms_root, relative)
                    if rom.is_file():
                        scraped[relative] = cached_metadata(db, system, relative, rom)

    root = deepcopy(existing_root)
    if scummvm_games is not None:
        excluded = [game for game in root.findall('game')
                    if path_key(game.findtext('path') or '', _gamelist_dir) not in scummvm_games]
        for game in excluded:
            root.remove(game)
        report(f'ScummVM: excluded {len(excluded)} non-launcher XML entries; previous XML is backed up on save')
    root_entries = game_entries(root, path_root=_gamelist_dir)

    report(f"checking local ROMs and media: 0/{len(rows)}")
    last_update = monotonic()
    for number, row in enumerate(rows, 1):
        if monotonic() - last_update >= 2:
            report(f"checking local ROMs and media: {number}/{len(rows)}; images={stats['with_image']}, videos={stats['with_video']}")
            last_update = monotonic()
        stats["total"] += 1
        filename     = str(row["filename"])
        title        = str(row["title"])
        stem         = Path(filename).stem
        relative_path = Path(str(row["relative_path"]))
        if is_managed_media_path(relative_path.relative_to(folder_name)):
            continue

        # Verify the ROM file exists using the full relative path from the DB
        # (handles folder-based systems where the file lives in a subfolder).
        rom_path = safe_path(roms_root, relative_path.as_posix())
        if not rom_path.exists():
            stats["skipped_missing"] += 1
            continue

        # Build the gamelist <path> value relative to system_dir so that
        # folder-based systems (switch, ps2, etc.) reference the correct
        # subfolder path (e.g. ./GameTitle/GameTitle.nsp) rather than the
        # flat filename (./GameTitle.nsp which would not resolve in-emulator).
        try:
            rel_from_system = relative_path.relative_to(folder_name)
        except ValueError:
            rel_from_system = Path(filename)
        path_value = f"./{rom_path_prefix}{rel_from_system}"

        # Resolve media from the media root (parent folder for subpath systems).
        preserved = existing.get(path_key(path_value), {})
        media: dict[str, str | None] = {}
        parent = str(Path(path_value).parent)
        for field, _ in _MEDIA_FIELDS:
            state = inspect_media(media_index, stem, title, field,
                                  parent="" if parent == "." else parent,
                                  existing=preserved.get(field),
                                  allow_title=title_counts[title.casefold()] == 1,
                                  allow_recursive=stem_owners[stem.casefold()] == 1)
            if stem_counts[(str(relative_path.parent), stem.casefold())] > 1 and state.status != "linked":
                media[field] = None
                continue
            media[field] = state.path if state.status in ("linked", "unlinked") else None
        if media.get("image"):
            stats["with_image"] += 1
        if media.get("video"):
            stats["with_video"] += 1

        # Build metadata from ROMM / MAME.
        romm_name      = row["romm_name"]
        rating         = _rating_str(row["total_rating"])
        year           = row["romm_year"] or row["mame_year"]
        genres         = str(row["genres"]) if row["genres"] else None
        player_ct      = row["player_count"]
        mame_mfr       = row["mame_manufacturer"]
        romm_summary   = str(row["romm_summary"]) if row["romm_summary"] else None
        romm_developer = str(row["romm_developer"]) if row["romm_developer"] else None
        romm_publisher = str(row["romm_publisher"]) if row["romm_publisher"] else None

        preserved = existing.get(path_key(path_value), {})
        metadata: dict[str, str | None] = {
            "rating":      rating,
            "releasedate": _releasedate_str(year),
            "genre":       _first(genres),
            "players":     _players_str(player_ct),
            # developer: ROMM > MAME manufacturer > preserved from existing gamelist
            "developer":   romm_developer or (str(mame_mfr) if mame_mfr else preserved.get("developer")),
            # publisher: ROMM > preserved from existing gamelist
            "publisher":   romm_publisher or preserved.get("publisher"),
            # description: ROMM summary > preserved from existing gamelist
            "desc":        romm_summary or preserved.get("desc"),
        }
        cached = scraped.get(str(relative_path), {})
        metadata = {key: value or cached.get(key) for key, value in metadata.items()}
        if any(v for v in metadata.values()):
            stats["with_metadata"] += 1

        # Display name: ROMM name > parsed title.
        # Guard against ROMM returning the raw filename as the name (e.g.
        # '1942.zip' instead of a display title).  If the ROMM name matches
        # the filename or the bare stem, it adds no value — use the inventory-
        # parsed title instead.
        if romm_name and str(romm_name) not in (filename, stem):
            display_name = str(romm_name)
        else:
            display_name = cached.get("name") or title

        merge_game(root, path_value, {"name": display_name, **metadata, **media},
                   media_fields=frozenset(media), entries=root_entries)

    stats["written"] = len(root.findall("game"))
    report(f"checked {len(rows)}/{len(rows)}; images={stats['with_image']}, videos={stats['with_video']}, missing ROMs={stats['skipped_missing']}")

    if rendered is not None:
        rendered(root)
    if dry_run:
        report("preview complete; local XML prepared; no files written")
        return stats

    report("saving gamelist.xml; backing up previous XML if changed")
    changed = write_gamelist(gamelist_path, root, expected=existing_root)
    report("saved gamelist.xml" if changed else "gamelist.xml already up to date")
    return stats


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def run_gen_gamelist(
    config: dict[str, object],
    systems: list[str],
    mappings: dict[str, dict[str, object]],
    *,
    dry_run: bool = False,
    prepare_only: bool = False,
) -> tuple[dict[Path, ET.Element], dict[Path, ET.Element]]:
    paths = config.get("paths", {})
    if not isinstance(paths, dict):
        raise ValueError("Config key 'paths' must be a mapping")

    roms_root     = Path(str(paths["roms"])).expanduser()
    database_path = Path(str(paths["database"])).expanduser()

    mode = 'LOCAL CHECK' if prepare_only else 'DRY RUN (no writes)' if dry_run else 'EXECUTE (update local XML)'
    print(f"gen-gamelist: {mode}; {len(systems)} systems", flush=True)
    print(f"Inventory: {database_path}", flush=True)
    print("Checking inventory database...", flush=True)
    if not database_path.exists():
        raise FileNotFoundError(f"Inventory database not found: {database_path}")

    try:
        from rich.console import Console
        from rich.table import Table
        console = Console()
    except ImportError:
        console = None  # type: ignore[assignment]

    rows_out = []
    errors = 0
    staged: dict[Path, ET.Element] = {}
    originals: dict[Path, ET.Element] = {}
    for system in systems:
        print(f"{system}: starting local media check...", flush=True)
        nas_folder = None
        sys_meta = mappings.get(system, {})
        if isinstance(sys_meta, dict) and sys_meta.get("nas"):
            nas_folder = str(sys_meta["nas"])

        folder_name = nas_folder or system
        system_dir  = roms_root / folder_name
        if not system_dir.is_dir():
            rows_out.append((system, folder_name, "—", "—", "—", "—", "folder not found"))
            continue

        # For subpath systems (e.g. arcade/mame2003-plus), media and gamelist.xml
        # live in the parent folder (arcade/) per Batocera convention.
        # ROM <path> entries are prefixed with the subfolder name.
        if nas_folder and "/" in nas_folder:
            parent_nas     = nas_folder.rsplit("/", 1)[0]
            subfolder_name = nas_folder.rsplit("/", 1)[1]
            media_dir      = roms_root / parent_nas
            gamelist_dir   = roms_root / parent_nas
            rom_path_prefix = f"{subfolder_name}/"
            # Derive the ROMM canonical system: find the mapping key whose NAS
            # folder equals parent_nas (e.g. 'arcade' → 'arcade').  Fall back
            # to the bare parent folder name when no explicit mapping exists.
            romm_system: str | None = None
            for sys_key, sys_meta in mappings.items():
                sys_nas = sys_meta.get("nas") if isinstance(sys_meta, dict) else None
                if (sys_nas or sys_key) == parent_nas:
                    romm_system = sys_key
                    break
            romm_system = romm_system or parent_nas
        else:
            media_dir       = system_dir
            gamelist_dir    = system_dir
            rom_path_prefix = ""
            romm_system     = system  # no subpath — romm canonical == system

        try:
            if gamelist_dir not in originals:
                originals[gamelist_dir] = read_gamelist(gamelist_dir / "gamelist.xml")
            stats = generate_gamelist(
                system, roms_root, database_path,
                nas_folder=folder_name,
                media_dir=media_dir,
                gamelist_dir=gamelist_dir,
                rom_path_prefix=rom_path_prefix,
                romm_system=romm_system,
                dry_run=dry_run or prepare_only,
                progress=lambda message: print(message, flush=True),
                base_root=staged.get(gamelist_dir, originals[gamelist_dir]),
                rendered=lambda root, folder=gamelist_dir: staged.__setitem__(folder, root),
            )
            gamelist = gamelist_dir / "gamelist.xml"
            status = "local XML prepared" if prepare_only else "DRY RUN" if dry_run else f"written → {gamelist}"
            rows_out.append((
                system,
                folder_name,
                str(stats["written"]),
                str(stats["with_image"]),
                str(stats["with_video"]),
                str(stats["with_metadata"]),
                status,
            ))
        except PermissionError as exc:
            errors += 1
            rows_out.append((system, folder_name, "—", "—", "—", "—", f"permission denied (try sudo): {exc}"))
        except Exception as exc:
            errors += 1
            rows_out.append((system, folder_name, "—", "—", "—", "—", f"ERROR: {exc}"))

    columns = ("System", "Folder", "Entries", "w/Image", "w/Video", "w/Metadata", "Output")
    if console:
        table = Table(title="gen-gamelist")
        for col in columns:
            table.add_column(col)
        for row in rows_out:
            table.add_row(*row)
        console.print(table)
    else:
        print(" | ".join(columns))
        for row in rows_out:
            print(" | ".join(row))
    if errors:
        raise ValueError(f"Gamelist generation failed for {errors} system(s); existing unreadable XML was preserved")
    return staged, originals
