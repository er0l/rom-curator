"""Missing-only acquisition through ROMM or the optional direct ScreenScraper adapter."""

from contextlib import closing
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
import time

import httpx

from core.gamelist import game_entries, merge_game, write_gamelist
from core.media import cached_metadata, readonly_database, safe_path
from core.media_download import download_media
from core.media_library import load_library
from core.screenscraper import GameResult, ScreenScraper, ScraperError, StopScraping, load_credentials


CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS scrape_results (
    system TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    sha1 TEXT NOT NULL,
    game_id TEXT,
    metadata_json TEXT NOT NULL,
    media_json TEXT NOT NULL,
    checked_at INTEGER NOT NULL,
    PRIMARY KEY (system, relative_path)
)
"""

DESTINATIONS = {
    "image": ("images", "-image"), "screenshot": ("screenshots", ""),
    "marquee": ("images", "-marquee"), "video": ("videos", "-video"),
    "manual": ("manuals", "-manual"),
}


def fingerprint(rom: Path, system_id: int, languages: list[str], regions: list[str]) -> str:
    stat = rom.stat()
    return json.dumps([stat.st_size, stat.st_mtime_ns, system_id, languages, regions])


def checksum(rom: Path) -> str:
    with rom.open("rb") as handle:
        return hashlib.file_digest(handle, "sha1").hexdigest()


def cached_result(db: sqlite3.Connection, game, key: str, refresh: bool) -> tuple[bool, GameResult | None]:
    if refresh:
        return False, None
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='scrape_results'").fetchone():
        return False, None
    row = db.execute("SELECT * FROM scrape_results WHERE system=? AND relative_path=? AND fingerprint=?",
                     (game.system, game.relative_path, key)).fetchone()
    if row is None:
        return False, None
    if not row["game_id"]:
        return time.time() - row["checked_at"] < 86400, None
    return True, GameResult(row["game_id"], json.loads(row["metadata_json"]), json.loads(row["media_json"]))


def save_result(db: sqlite3.Connection, game, key: str, sha1: str, result: GameResult | None) -> None:
    db.execute("""INSERT OR REPLACE INTO scrape_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
               (game.system, game.relative_path, key, sha1, result.game_id if result else None,
                json.dumps(result.metadata if result else {}), json.dumps(result.media if result else {}),
                int(time.time())))
    db.commit()


def run_scrape_media(config: dict, mappings: dict, *, systems: list[str] | None,
                     types: list[str], execute: bool = False, lookup: bool = False,
                     limit: int | None = None, refresh: bool = False,
                     no_gamelist: bool = False, provider: str = "romm",
                     rom_file: str | Path | None = None) -> bool:
    """Use ROMM by default; the direct ScreenScraper adapter is explicitly opt-in."""
    if provider == "romm":
        from tools.romm_media import run_romm_media
        return run_romm_media(config, mappings, systems=systems, types=types,
                              execute=execute, lookup=lookup, limit=limit,
                              refresh=refresh, no_gamelist=no_gamelist, rom_file=rom_file)
    if provider != "screenscraper":
        raise ValueError("Provider must be romm or screenscraper")
    return _run_screenscraper(config, mappings, systems=systems, types=types,
                              execute=execute, lookup=lookup, limit=limit,
                              refresh=refresh, no_gamelist=no_gamelist, rom_file=rom_file)


def _run_screenscraper(config: dict, mappings: dict, *, systems: list[str] | None,
                       types: list[str], execute: bool = False, lookup: bool = False,
                       limit: int | None = None, refresh: bool = False,
                       no_gamelist: bool = False, rom_file: str | Path | None = None) -> bool:
    """Return False on partial failure; a plain dry run is entirely offline."""
    if execute and lookup:
        raise ValueError("Use --execute or --lookup, not both")
    if limit is not None and limit < 1:
        raise ValueError("--limit must be positive")
    games, xml_roots = load_library(config, mappings, systems, types, rom_file=rom_file)
    originals = {root: deepcopy(xml) for root, xml in xml_roots.items()}
    xml_entries = {root: game_entries(xml, path_root=root) for root, xml in xml_roots.items()}
    settings = config.get("screenscraper") or {}
    if not isinstance(settings, dict):
        raise ValueError("screenscraper must be a mapping")
    system_ids = settings.get("systems") or {}
    languages = settings.get("languages") or ["en"]
    regions = settings.get("regions") or ["us", "eu", "wor", "jp"]
    if (not isinstance(system_ids, dict) or not isinstance(languages, list)
            or not isinstance(regions, list) or not all(isinstance(x, str) for x in languages + regions)):
        raise ValueError("Invalid ScreenScraper systems/languages/regions configuration")
    max_rom_bytes = int(settings.get("max_rom_bytes", 256 * 1024 * 1024))
    max_media_bytes = int(settings.get("max_media_bytes", 100 * 1024 * 1024))
    if min(max_rom_bytes, max_media_bytes) <= 0:
        raise ValueError("ScreenScraper byte limits must be positive")
    database = Path(config["paths"]["database"]).expanduser()
    errors = 0
    processed = 0
    downloaded = 0
    touched_roots = set()
    online = execute or lookup
    provider = None
    with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(60, connect=15)) as client, closing(
        sqlite3.connect(database) if execute else readonly_database(database)
    ) as db:
        db.row_factory = sqlite3.Row
        if execute:
            db.execute(CACHE_SCHEMA)
            db.commit()
        def online_provider() -> ScreenScraper:
            nonlocal provider
            if provider is None:
                provider = ScreenScraper(load_credentials(config), client, delay=float(settings.get("delay", 1.0)))
                provider.check_account()
            return provider
        try:
            for game in games:
                missing = [kind for kind, state in game.media.items() if state.status == "missing"]
                ambiguous = any(state.status == "ambiguous" for state in game.media.values())
                fields = {kind: state.path for kind, state in game.media.items()
                          if state.status in ("linked", "unlinked")}
                if any(state.status == "invalid" for state in game.media.values()):
                    print(f"Invalid existing media left untouched: {game.relative_path}")
                    errors += 1
                if ambiguous:
                    print(f"SKIP ambiguous media ownership: {game.relative_path}")
                    errors += 1
                    continue
                if not missing:
                    if execute and not no_gamelist:
                        metadata = cached_metadata(db, game.system, game.relative_path, game.rom)
                        merge_game(xml_roots[game.root], game.xml_path, {"name": game.title, **metadata, **fields},
                                   media_fields=frozenset(types), entries=xml_entries[game.root])
                        touched_roots.add(game.root)
                    continue
                if limit is not None and processed >= limit:
                    break
                processed += 1
                print(f"{game.relative_path}: missing {','.join(missing)}")
                try:
                    system_id = int(system_ids.get(game.system, 0))
                    if system_id <= 0:
                        print(f"  Configure screenscraper.systems.{game.system} with its provider system ID")
                        if online:
                            errors += 1
                        continue
                    key = fingerprint(game.rom, system_id, languages, regions)
                    hit, result = cached_result(db, game, key, refresh)
                    if not hit and not online:
                        print("  Availability unknown (offline plan); --lookup queries the provider")
                        continue
                    if not hit:
                        if game.rom.stat().st_size > max_rom_bytes:
                            print(f"  SKIP ROM above checksum limit ({max_rom_bytes} bytes)")
                            errors += 1
                            continue
                        sha1 = checksum(game.rom)
                        result = online_provider().lookup(game.rom, system_id, sha1, languages, regions)
                        if key != fingerprint(game.rom, system_id, languages, regions):
                            raise ScraperError("ROM changed during identification; retry after inventory")
                        if execute:
                            save_result(db, game, key, sha1, result)
                    if result is None:
                        print("  No verified provider match (cached misses expire after 24 hours)")
                        continue
                    if execute and not no_gamelist:
                        merge_game(xml_roots[game.root], game.xml_path,
                                   {"name": game.title, **result.metadata, **fields},
                                   media_fields=frozenset(types), entries=xml_entries[game.root])
                        touched_roots.add(game.root)
                    for kind in missing:
                        offer = result.media.get(kind)
                        if offer is None:
                            print(f"  {kind}: unavailable for configured regions")
                            continue
                        if not execute:
                            print(f"  {kind}: available ({'cache' if hit else 'provider preview'})")
                            continue
                        folder, suffix = DESTINATIONS[kind]
                        relative = Path(folder) / game.parent / (game.rom.stem + suffix)
                        destination = safe_path(game.root, relative.as_posix())
                        try:
                            path = download_media(online_provider(), system_id, result.game_id, kind, offer,
                                                  destination, max_media_bytes)
                            fields[kind] = "./" + path.relative_to(game.root).as_posix()
                            downloaded += 1
                            print(f"  {kind}: downloaded")
                            if not no_gamelist:
                                merge_game(xml_roots[game.root], game.xml_path, {kind: fields[kind]},
                                           media_fields=frozenset(types), entries=xml_entries[game.root])
                        except StopScraping:
                            raise
                        except (OSError, ScraperError) as exc:
                            # OSError filenames are local; HTTP exceptions never escape the adapter.
                            print(f"  {kind}: ERROR {exc}")
                            errors += 1
                except StopScraping:
                    raise
                except (ScraperError, OSError) as exc:
                    print(f"  ERROR {exc}")
                    errors += 1
        except StopScraping as exc:
            print(f"STOP: {exc}")
            errors += 1
        finally:
            if execute and not no_gamelist:
                for root in sorted(touched_roots):
                    write_gamelist(root / "gamelist.xml", xml_roots[root], expected=originals[root])
    print(f"{'EXECUTED' if execute else 'LOOKUP PREVIEW' if lookup else 'OFFLINE PLAN'}: "
          f"{processed} games need media; {downloaded} downloads; {errors} errors")
    return errors == 0
