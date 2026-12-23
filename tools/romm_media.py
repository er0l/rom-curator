"""Missing-only media acquisition through ROMM, with offline plans by default."""

from collections import defaultdict
from contextlib import closing
from copy import deepcopy
from pathlib import Path

import httpx

from core.database import InventoryDatabase
from core.gamelist import game_entries, merge_game, write_gamelist
from core.mappings import load_layouts
from core.media import media_root, path_key, readonly_database, safe_path
from core.media_library import load_library
from core.media_provider import ScraperError, StopScraping
from core.romm_media import RommMedia, matching_record, result_from_record


DESTINATIONS = {
    "image": ("images", "-image"), "screenshot": ("screenshots", ""),
    "marquee": ("images", "-marquee"), "video": ("videos", "-video"),
    "manual": ("manuals", "-manual"),
}


def run_romm_media(config: dict, mappings: dict, *, systems: list[str] | None,
                   types: list[str], execute: bool = False, lookup: bool = False,
                   limit: int | None = None, refresh: bool = False,
                   no_gamelist: bool = False, rom_file: str | Path | None = None,
                   local_only: bool = False, text_fields: tuple[str, ...] = ("desc",),
                   xml_roots: dict | None = None, expected_roots: dict | None = None) -> bool:
    if execute and lookup:
        raise ValueError("Use --execute or --lookup, not both")
    if limit is not None and limit < 1:
        raise ValueError("--limit must be positive")
    settings = config.get("romm") or {}
    if not isinstance(settings, dict):
        raise ValueError("romm must be a mapping")
    max_bytes = int(settings.get("max_media_bytes", 100 * 1024 * 1024))
    if max_bytes <= 0:
        raise ValueError("romm.max_media_bytes must be positive")
    mode = "EXECUTE LOCAL" if execute and local_only else "EXECUTE" if execute else "LOOKUP PREVIEW" if lookup else "OFFLINE PLAN"
    detail = ("link existing media and cached metadata; no provider requests or downloads" if execute and local_only else
              "download missing media and update local metadata" if execute else
              "check current ROMM availability; no local writes" if lookup else
              "local files and cached availability only; no network or writes")
    print(f"{mode} (ROMM): {detail}", flush=True)
    if rom_file is not None:
        print(f"Selected ROM: {rom_file}", flush=True)
    games, roots = load_library(config, mappings, systems, types, rom_file=rom_file,
                                progress=lambda message: print(message, flush=True), xml_roots=xml_roots)
    print(f"Local check complete: {len(games)} selected games; checking ROMM cache...", flush=True)
    originals = {root: deepcopy(expected_roots[root] if expected_roots is not None else xml) for root, xml in roots.items()}
    indices = {root: game_entries(xml, path_root=root) for root, xml in roots.items()}
    original_entries = {root: game_entries(xml, path_root=root) for root, xml in originals.items()}
    mapping_path = Path(config["paths"].get("mappings", "mappings/systems.yaml"))
    if not mapping_path.is_absolute():
        mapping_path = Path(config.get("_config_dir", Path.cwd())) / mapping_path
    layouts = load_layouts(mapping_path.parent / "layouts")
    slug_index = {str(row["nas"]): key for key, row in mappings.items()}
    slug_index.update({key: key for key in mappings})
    slug_index.update({slug: key for key, slugs in layouts.get("romm", {}).items() for slug in slugs})
    database = Path(config["paths"]["database"]).expanduser()
    if execute:
        with InventoryDatabase(database) as db:
            db.initialize()
    errors = downloaded = processed = unavailable = unknown = 0
    touched = set(roots) if xml_roots is not None and execute and not no_gamelist else set()
    provider = None
    with closing(readonly_database(database)) as db:
        if rom_file is not None:
            records = [dict(row) for row in db.execute("SELECT * FROM romm_roms WHERE fs_name = ?", (games[0].rom.name,))]
        else:
            records = [dict(row) for row in db.execute("SELECT * FROM romm_roms")]
    by_filename = defaultdict(list)
    for row in records:
        by_filename[row.get("fs_name")].append(row)
    owners = defaultdict(set)
    for key, row in mappings.items():
        owners[media_root(str(row["nas"]))].add(key)
    with httpx.Client(timeout=httpx.Timeout(60, connect=15), follow_redirects=False) as client:
        def romm() -> RommMedia:
            nonlocal provider
            if provider is None:
                provider = RommMedia.from_config(config, client)
            return provider

        def merge(game, fields, metadata):
            if execute and not no_gamelist:
                media_fields = frozenset(types)
                original = original_entries[game.root].get(path_key(game.xml_path))
                provider_name = metadata.get("name")
                if (expected_roots is not None and provider_name and provider_name not in (game.rom.name, game.rom.stem)
                        and (original is None or not (original.findtext("name") or "").strip())):
                    # A newly generated filename fallback is not user-authored text.
                    media_fields |= {"name"}
                merge_game(roots[game.root], game.xml_path, {"name": game.title, **metadata, **fields},
                           media_fields=media_fields, entries=indices[game.root])
                touched.add(game.root)

        try:
            for game in games:
                if any(state.status == "ambiguous" for state in game.media.values()):
                    print(f"SKIP ambiguous local media ownership: {game.relative_path}")
                    errors += 1
                    continue
                if any(state.status == "invalid" for state in game.media.values()):
                    print(f"Invalid existing media left untouched: {game.relative_path}")
                    errors += 1
                missing = [kind for kind, state in game.media.items() if state.status == "missing"]
                fields = {kind: state.path for kind, state in game.media.items()
                          if state.status in ("linked", "unlinked")}
                missing_text = [field for field in text_fields if not (game.existing.get(field) or "").strip()]
                needs_metadata = bool(missing_text)
                if rom_file is not None:
                    print(f"{game.relative_path}:", flush=True)
                    for kind, state in game.media.items():
                        print(f"  {kind}: {state.status}" + (f" ({state.path})" if state.path else ""), flush=True)
                    print(f"  text metadata: {'description present' if not needs_metadata else 'description missing'}", flush=True)
                if not missing and not needs_metadata and not refresh:
                    if rom_file is not None:
                        print("  No missing media or description for the requested types.", flush=True)
                    merge(game, fields, {})
                    continue
                if limit is not None and processed >= limit:
                    break
                processed += 1
                print(f"{game.relative_path}: missing {','.join(missing) or 'text metadata'}")
                try:
                    co_systems = owners[game.root.relative_to(Path(config["paths"]["roms"]).expanduser()).as_posix()]
                    cached = matching_record(game, by_filename[game.rom.name], co_systems)
                    result = result_from_record(cached) if cached else None
                    # Refresh current resources when cached availability cannot satisfy the request.
                    need_lookup = (lookup or refresh or result is None or any(kind not in result.media for kind in missing)
                                   or any(not result.metadata.get(field) for field in missing_text))
                    if (execute or lookup) and need_lookup and not local_only:
                        print("  Querying ROMM for this game's metadata and media availability...", flush=True)
                        record = romm().lookup(game, slug_index, co_systems, cached)
                        result = result_from_record(record) if record else None
                        if record and execute:
                            with InventoryDatabase(database) as cache:
                                cache.upsert_romm_rom(record)
                                cache.commit()
                    if result is None:
                        print("  No exact ROMM association; run romm-sync or check ROMM's ROM filename/platform")
                        merge(game, fields, {})
                        continue
                    merge(game, fields, result.metadata)
                    for kind in missing:
                        if local_only:
                            unknown += 1
                            continue
                        offer = result.media.get(kind)
                        if not offer:
                            if not (execute or lookup):
                                unknown += 1
                                print(f"  {kind}: absent from ROMM cache; --lookup checks current availability")
                            else:
                                unavailable += 1
                                print(f"  {kind}: not available in ROMM; enable it in ROMM scan.media and update metadata there")
                            continue
                        if not execute:
                            print(f"  {kind}: available in {'ROMM' if lookup else 'ROMM cache'}")
                            continue
                        folder, suffix = DESTINATIONS[kind]
                        destination = safe_path(game.root, (Path(folder) / game.parent / (game.rom.stem + suffix)).as_posix())
                        try:
                            print(f"  {kind}: downloading from ROMM...", flush=True)
                            path = romm().download(kind, offer, destination, max_bytes)
                            fields[kind] = "./" + path.relative_to(game.root).as_posix()
                            downloaded += 1
                            merge(game, fields, result.metadata)
                            print(f"  {kind}: downloaded from ROMM")
                        except StopScraping:
                            raise
                        except (ScraperError, OSError) as exc:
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
            for root in sorted(touched):
                write_gamelist(root / "gamelist.xml", roots[root], expected=originals[root])
    mode = "EXECUTED" if execute else "LOOKUP PREVIEW" if lookup else "OFFLINE PLAN"
    print(f"{mode} (ROMM): {processed} games; {downloaded} downloads; {unavailable} unavailable resources; {unknown} unknown; {errors} errors")
    if not (execute or lookup):
        print("Use --lookup to check current ROMM availability, or --execute to download missing media and update gamelist.xml.", flush=True)
    return errors == 0
