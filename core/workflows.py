"""Task-level workflows shared by the CLI and guided terminal menu."""

from __future__ import annotations

from collections import Counter
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile

from core.compat import load_compat_lists
from core.exporter import ExportPlan, _ARCADE_SUBSYSTEMS, _format_bytes, create_export_plan
from core.inventory import run_inventory
from core.mappings import is_valid_nas_path, load_layouts, load_system_mappings, validate_layouts, validate_system_mappings
from core.media import readonly_database, safe_path
from core.profiles import load_profiles, selected_systems, validate_profile


def configured(config: dict) -> dict:
    """Give every workflow operation the same absolute paths."""
    result = deepcopy(config)
    directory = Path(config.get("_config_dir", Path.cwd())).absolute()
    result["_config_dir"] = str(directory)
    for key, value in result["paths"].items():
        path = Path(str(value)).expanduser()
        result["paths"][key] = str(path if path.is_absolute() else directory / path)
    return result


def definitions(config: dict) -> tuple[dict, dict]:
    path = Path(config["paths"]["mappings"])
    mappings = load_system_mappings(path)
    layouts = load_layouts(path.parent / "layouts")
    errors = [issue.message for issue in (*validate_system_mappings(mappings), *validate_layouts(layouts, mappings))
              if issue.level == "error"]
    if errors:
        raise ValueError("; ".join(errors))
    if any(not is_valid_nas_path(key) or len(Path(key).parts) != 1 for key in mappings):
        raise ValueError("Canonical system names must be single safe directory names")
    for target, systems in layouts.items():
        for aliases in systems.values():
            if any(not is_valid_nas_path(alias) or any(char in alias for char in "\n\r\0") for alias in aliases):
                raise ValueError(f"Unsafe folder alias in {target} layout")
    return mappings, layouts


def romm_ready(config: dict) -> bool:
    from core.romm_sync import _load_env
    _load_env(config)
    url = os.environ.get("ROMM_URL") or (config.get("romm") or {}).get("url")
    return bool(url and os.environ.get("ROMM_TOKEN"))


def scope(config: dict, mappings: dict, systems: list[str] | None,
          rom: str | None = None) -> list[str]:
    root = Path(config["paths"]["roms"])
    if not root.is_dir():
        raise ValueError(f"ROM root unavailable: {root}. Check the NAS mount before continuing.")
    if systems:
        unknown = sorted(set(systems) - mappings.keys())
        if unknown:
            raise ValueError("Unknown systems: " + ", ".join(unknown))
    if rom:
        requested = Path(rom).expanduser()
        relative = requested.relative_to(root) if requested.is_absolute() else requested
        path = safe_path(root, relative.as_posix())
        if not path.is_file():
            raise ValueError(f"ROM not found: {rom}")
        owners = [key for key, meta in mappings.items() if path.is_relative_to(root / meta["nas"])]
        if not owners:
            raise ValueError("The selected ROM is not inside a mapped system folder")
        owner = max(owners, key=lambda key: len(Path(mappings[key]["nas"]).parts))
        if systems and owner not in systems:
            raise ValueError("The selected ROM is outside the requested systems")
        systems = [owner]
    selected = systems or [key for key, meta in mappings.items() if (root / meta["nas"]).is_dir()]
    missing = [key for key in selected if not (root / mappings[key]["nas"]).is_dir()]
    if missing:
        raise ValueError("System folders unavailable: " + ", ".join(missing) + ". Check the NAS mount.")
    if not selected:
        raise ValueError("No mapped system folders found. Run mappings --check-nas.")
    return sorted(set(selected))


@contextmanager
def working_database(config: dict, *, execute: bool):
    """Previews scan a disposable SQLite snapshot, never the persistent index."""
    if execute:
        yield config
        return
    with tempfile.TemporaryDirectory(prefix="rom-curator-preview-") as directory:
        preview = deepcopy(config)
        path = Path(directory) / "inventory.sqlite"
        original = Path(config["paths"]["database"])
        if original.exists():
            with closing(readonly_database(original)) as source, closing(sqlite3.connect(path)) as destination:
                source.backup(destination)
        preview["paths"]["database"] = str(path)
        yield preview


def banner(task: str, execute: bool) -> None:
    print(f"{task}: {'EXECUTE' if execute else 'PREVIEW — no library or device changes'}", flush=True)


def refresh_library(config: dict, systems: list[str] | None = None, *,
                    execute: bool = False, offline: bool = False) -> bool:
    config = configured(config)
    mappings, layouts = definitions(config)
    systems = scope(config, mappings, systems)
    banner("Refresh library", execute)
    print("1/2 Update inventory: " + ", ".join(systems), flush=True)
    with working_database(config, execute=execute) as working:
        run_inventory(working, systems=systems, mappings=mappings, display_database=False)
        ready = not offline and romm_ready(config)
        if ready and execute:
            from core.romm_sync import run_romm_sync
            print("2/2 Refresh ROMM metadata cache (whole ROMM library)", flush=True)
            run_romm_sync(config, mappings, layouts=layouts)
        elif ready:
            print("2/2 Would refresh ROMM metadata cache; preview stays offline")
        else:
            print("2/2 ROMM skipped: " + ("offline requested" if offline else "credentials not configured"))
    print("Library refreshed." if execute else "Preview finished. Add --execute to refresh the saved index.")
    return True


def complete_media(config: dict, systems: list[str] | None = None, *, rom: str | None = None,
                   execute: bool = False, offline: bool = False,
                   types: list[str] | None = None) -> bool:
    if rom is None:
        return enrich_gamelists(config, systems, execute=execute, offline=offline, types=types)
    from core.media_library import load_library
    from tools.romm_media import run_romm_media
    config = configured(config)
    mappings, _ = definitions(config)
    systems = scope(config, mappings, systems, rom)
    types = types or ["image", "video", "manual"]
    banner("Complete media", execute)
    print("1/3 Refresh inventory for the selected systems", flush=True)
    with working_database(config, execute=execute) as working:
        run_inventory(working, systems=systems, mappings=mappings, display_database=False)
        local = offline or not romm_ready(config)
        print("2/3 " + ("Link local media and cached descriptions (no downloads)" if local else
                          "Reuse local media, fetch missing ROMM resources and update XML"), flush=True)
        success = run_romm_media(working, mappings, systems=systems, types=types,
                                 execute=execute, rom_file=rom, local_only=local)
        print("3/3 Check remaining media", flush=True)
        games, _ = load_library(working, mappings, systems, types, rom_file=rom)
        counts = Counter(state.status for game in games for state in game.media.values())
        print(f"{len(games)} games: " + ", ".join(f"{key}={counts[key]}" for key in
              ("linked", "unlinked", "missing", "invalid", "ambiguous")))
        if counts["missing"]:
            print("Missing resources remain. " + ("Configure ROMM or omit --offline to download them." if local else
                  "Availability depends on the resources stored in ROMM; run an Update Metadata scan there if needed."))
        if counts["invalid"] or counts["ambiguous"]:
            success = False
            print("Some assets need attention; existing invalid or ambiguous files were left untouched.")
    print("Media workflow finished." if execute else "Preview finished. Add --execute to download/link media and update XML.")
    return success


def enrich_gamelists(config: dict, systems: list[str] | None = None, *,
                     execute: bool = False, offline: bool = False,
                     types: list[str] | None = None) -> bool:
    """Merge existing/new ROM entries, resolve local assets, then ask ROMM for gaps.

    XML stays in memory until local and provider work have finished. Each shared
    output file is backed up/written once, with its original contents checked.
    """
    from core.media_library import load_library
    from tools.gen_gamelist import run_gen_gamelist
    from tools.romm_media import run_romm_media

    config = configured(config)
    mappings, _ = definitions(config)
    systems = scope(config, mappings, systems)
    types = types or ["image", "video", "manual"]
    banner("Generate/enrich gamelists", execute)
    print("1/4 Refresh inventory, including unlisted ROMs", flush=True)
    with working_database(config, execute=execute) as working:
        run_inventory(working, systems=systems, mappings=mappings, display_database=False)
        print("2/4 Preserve existing XML, add new ROMs, and resolve local media/cached text first", flush=True)
        staged, originals = run_gen_gamelist(working, systems, mappings, dry_run=not execute, prepare_only=True)
        local = offline or not romm_ready(config)
        print("3/4 " + ("Local-only completion; no ROMM requests" if local else
                          "Ask ROMM only for media/text still missing after local checks"), flush=True)
        success = run_romm_media(working, mappings, systems=systems, types=types,
                                 execute=execute, local_only=local,
                                 text_fields=("desc", "rating", "releasedate", "developer", "publisher", "genre", "players"),
                                 xml_roots=staged, expected_roots=originals)
        print("4/4 Check final local coverage" if execute else "4/4 Summarize local coverage and proposed XML links", flush=True)
        games, _ = load_library(working, mappings, systems, types, xml_roots=staged)
        counts = Counter(state.status for game in games for state in game.media.values())
        print(f"{len(games)} live games: " + ", ".join(f"{key}={counts[key]}" for key in
              ("linked", "unlinked", "missing", "invalid", "ambiguous")))
        if counts["missing"]:
            print("Missing media remains. " + ("Configure ROMM or omit --offline to fetch it." if local else
                  "ROMM may not have these resources; update their metadata in ROMM if needed."))
        if counts["invalid"] or counts["ambiguous"]:
            success = False
            print("Invalid/ambiguous media needs attention and was not overwritten.")
    print("Gamelist enrichment finished." if execute else "Preview finished; add --execute to save XML and fetch missing ROMM resources.")
    return success


def _destination(value: str | None, label: str) -> str:
    if not value or value.startswith("-") or any(char in value for char in "\n\r\0"):
        raise ValueError(f"Set {label} in the profile or pass its destination option")
    if ":" not in value:
        value = str(Path(value).expanduser().absolute())
        if not Path(value).is_dir():
            raise ValueError(f"{label} is not an existing directory: {value}. Mount the device or create the intended root first.")
    return value


def _transfer_tree(source: Path, destination: str, *, execute: bool, backup: bool = True) -> None:
    if not source.exists():
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    command = ["rsync", "--recursive", "--times", "--copy-links", "--protect-args", "--itemize-changes", "--progress"]
    if backup:
        command.extend(["--backup", f"--backup-dir=.curator-backups/{stamp}"])
    if not execute:
        command.append("--dry-run")
    result = subprocess.run([*command, "--", str(source) + "/", destination.rstrip("/") + "/"], check=False)
    if result.returncode:
        raise RuntimeError(f"{'Frontend' if backup else 'ROM'} transfer failed (rsync exit {result.returncode}). Rerun device sync to retry.")


def _copy_frontend(source: Path, destination: str, *, execute: bool) -> None:
    _transfer_tree(source, destination, execute=execute)


def _transfer_roms(plan: ExportPlan, directory: Path, destination: str, *, execute: bool) -> None:
    # A single staged tree preserves aliases (including nested aliases) and
    # physical source routing. Only symlinks are staged, never ROM bytes.
    for item in plan.items:
        relative = item.destination.relative_to(plan.export_root)
        target = safe_path(directory, relative.as_posix())
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(item.source)
    _transfer_tree(directory, destination, execute=execute, backup=False)


def sync_device(config: dict, name: str, systems: list[str] | None = None, *,
                execute: bool = False, dest: str | None = None,
                media_dest: str | None = None, gamelists_dest: str | None = None) -> bool:
    from core.frontend_export import prepare_frontend, write_rom_manifest
    config = configured(config)
    mappings, layouts = definitions(config)
    profiles = load_profiles(Path(config["paths"]["profiles"]))
    if name not in profiles:
        raise ValueError(f"Unknown device '{name}'. Available: {', '.join(sorted(profiles))}")
    if not is_valid_nas_path(name) or len(Path(name).parts) != 1:
        raise ValueError("Profile names must be a single safe directory name")
    profile = profiles[name]
    errors = [issue.message for issue in validate_profile(profile, mappings, layouts) if issue.level == "error"]
    if errors:
        raise ValueError("; ".join(errors))
    available = selected_systems(profile, mappings)
    if systems and set(systems) - set(available):
        raise ValueError("Requested systems must be included in the device profile")
    unsupported = [key for key in (systems or available)
                   if not layouts.get(profile["target"], {}).get(key)]
    if systems and unsupported:
        raise ValueError(f"No verified {profile['target']} export mapping for: {', '.join(unsupported)}. "
                         "Check mappings --check-nas --target " + profile["target"])
    if unsupported:
        print(f"Skipping systems without a verified {profile['target']} export mapping: {', '.join(unsupported)}")
        available = [key for key in available if key not in unsupported]
    root = Path(config["paths"]["roms"])
    shared_arcade = "arcade" in mappings and (root / mappings["arcade"]["nas"]).is_dir()
    active = systems or [key for key in available if (root / mappings[key]["nas"]).is_dir()
                         or (key in _ARCADE_SUBSYSTEMS and shared_arcade)]
    if not active:
        raise ValueError("No folders for this device profile are available. Check the NAS mount and profile systems.")
    # Classified CPS/Neo Geo selections can be stored in the shared arcade folder.
    scan = [key for key in active if (root / mappings[key]["nas"]).is_dir()]
    unavailable = [key for key in active if key not in scan and not (key in _ARCADE_SUBSYSTEMS and shared_arcade)]
    if unavailable:
        raise ValueError("System folders unavailable: " + ", ".join(unavailable))
    if shared_arcade and set(active) & (_ARCADE_SUBSYSTEMS | {"arcade"}):
        scan.append("arcade")
    scan = scope(config, mappings, scan)
    dest = _destination(dest or (profile.get("rsync") or {}).get("dest"), "rsync.dest")
    frontend = profile.get("frontend") or {}
    kind = frontend.get("kind", "es-de" if profile["target"] == "emudeck" else "emulationstation")
    if kind == "es-de":
        media_dest = _destination(media_dest or frontend.get("media_dest"), "frontend.media_dest (--media-dest)")
        gamelists_dest = _destination(gamelists_dest or frontend.get("gamelists_dest"), "frontend.gamelists_dest (--gamelists-dest)")
        if len({dest.rstrip("/"), media_dest.rstrip("/"), gamelists_dest.rstrip("/")}) != 3:
            raise ValueError("ES-DE ROM, media and gamelist destinations must be separate roots")
    elif kind != "emulationstation":
        raise ValueError(f"Unsupported frontend: {kind}")
    local_roots = [Path(value).resolve() for value in (dest, media_dest, gamelists_dest) if value and ":" not in value]
    for destination in local_roots:
        if destination.is_relative_to(root.resolve()) or root.resolve().is_relative_to(destination):
            raise ValueError("Device destinations must be separate from the NAS ROM library")
        if any(destination != other and destination.is_relative_to(other) for other in local_roots):
            raise ValueError("Device ROM, media and gamelist destinations must not overlap")
    if shutil.which("rsync") is None:
        raise ValueError("rsync is required for device sync. Install it before continuing.")
    banner(f"Update device {name}", execute)
    from core.device_review import sync_exclusions
    excluded_paths = sync_exclusions(config, name, dest, root, systems=active)
    if excluded_paths:
        print(f"Saved decisions for this card: {len(excluded_paths)} ROM paths kept off", flush=True)
    print(f"ROM destination: {dest}; frontend: {kind}; destination deletion: disabled", flush=True)
    with working_database(config, execute=execute) as working, tempfile.TemporaryDirectory(prefix="rom-curator-device-") as temporary:
        print("1/4 Refresh inventory for this device", flush=True)
        run_inventory(working, systems=scan, mappings=mappings, display_database=False)
        selection = profile.get("selection") or {}
        compat = load_compat_lists(Path(config["paths"]["mappings"]).parent, str(selection["compat_chip"])) if selection.get("compat_chip") else {}
        print("2/4 Select games using the saved profile", flush=True)
        plan = create_export_plan(working["paths"]["database"], name, profile, mappings,
                                  Path(temporary) / "exports", roms_root=config["paths"]["roms"],
                                  systems_filter=active, layouts=layouts, compat_lists=compat,
                                  excluded_paths=excluded_paths)
        print(f"Selection: {len(plan.items)} files, {_format_bytes(plan.total_size)}")
        for system, summary in sorted(plan.summaries.items()):
            print(f"  {system}: {summary.selected} selected from {summary.seen}")
        print(f"Detailed filter breakdown remains available with: explain {name}")
        if not plan.items:
            print("No selected ROMs; nothing transferred.")
            return True
        print("3/4 Prepare filtered gamelists and matching media", flush=True)
        bundle = prepare_frontend(working, mappings, plan, Path(temporary) / "frontend", kind=kind)
        print(f"Prepared {bundle.games} game entries and {bundle.assets} media files; {bundle.unresolved} assets need attention")
        write_rom_manifest(plan)
        print("4/4 " + ("Transfer selected ROMs and frontend files" if execute else "Preview ROM and frontend transfers"), flush=True)
        _transfer_roms(plan, Path(temporary) / "rom-files", dest, execute=execute)
        _copy_frontend(bundle.roms, dest, execute=execute)
        if kind == "es-de":
            _copy_frontend(bundle.media, media_dest, execute=execute)
            _copy_frontend(bundle.gamelists, gamelists_dest, execute=execute)
        if execute:
            receipt_dir = Path(config["paths"]["exports"]) / name
            receipt_dir.mkdir(parents=True, exist_ok=True)
            receipt = {"profile": name, "destination": dest, "frontend": kind,
                       "media_destination": media_dest, "gamelists_destination": gamelists_dest,
                       "completed_at": datetime.now(timezone.utc).isoformat(), "unresolved_assets": bundle.unresolved,
                       "manifest": json.loads((plan.export_root / "manifest.json").read_text())}
            # Keep the exact successful selection for later inspection.
            receipt["files"] = {p.name: p.read_text().splitlines() for p in plan.export_root.glob("*.files")}
            handle, temporary_receipt = tempfile.mkstemp(prefix=".last-sync-", dir=receipt_dir)
            try:
                with os.fdopen(handle, "w") as output:
                    json.dump(receipt, output, indent=2)
                    output.write("\n")
                os.replace(temporary_receipt, receipt_dir / "last-sync.json")
            finally:
                Path(temporary_receipt).unlink(missing_ok=True)
    print("Device updated." if execute else "Preview finished. Add --execute to update the device.")
    return bundle.unresolved == 0


def show_status(config: dict) -> bool:
    """Describe readiness without scanning ROMs, contacting ROMM or writing files."""
    config = configured(config)
    mappings, layouts = definitions(config)
    root = Path(config["paths"]["roms"])
    print(f"Library: {root} — {'available' if root.is_dir() else 'UNAVAILABLE; check NAS mount'}")
    database = Path(config["paths"]["database"])
    if database.exists():
        try:
            from core.reporting import inventory_overview, print_inventory_overview
            with closing(readonly_database(database)) as db:
                overview = inventory_overview(db, mappings)
                last = db.execute("SELECT MAX(last_seen) FROM scan_state").fetchone()[0]
                cached = db.execute("SELECT COUNT(*) FROM romm_roms").fetchone()[0]
            print_inventory_overview(overview)
            stamp = datetime.fromtimestamp(last, timezone.utc).isoformat() if last else "not scanned"
            print(f"Inventory: latest file observation: {stamp} (not a guarantee every system is current)")
            print(f"ROMM: {'configured' if romm_ready(config) else 'not configured'}; {cached} cached records; connection not tested")
        except sqlite3.Error as exc:
            print(f"Inventory needs refresh: {exc}")
    else:
        print("Inventory: not created; library refresh will create it")
        print(f"ROMM: {'configured' if romm_ready(config) else 'not configured'}; connection not tested")
    print("Media: use media complete SYSTEM for a scoped preview of gaps and XML links")
    for name, profile in sorted(load_profiles(Path(config["paths"]["profiles"])).items()):
        errors = [issue.message for issue in validate_profile(profile, mappings, layouts) if issue.level == "error"]
        destination = (profile.get("rsync") or {}).get("dest")
        print(f"Device {name}: " + ("; ".join(errors) if errors else destination or "set rsync.dest or pass --dest"))
        receipt = Path(config["paths"]["exports"]) / name / "last-sync.json"
        if receipt.is_file():
            try:
                print("  Last successful workflow transfer: " + json.loads(receipt.read_text())["completed_at"])
            except (ValueError, KeyError):
                print("  Last-transfer receipt unreadable")
    print("Next: library refresh [SYSTEMS], media complete [SYSTEMS], or device sync PROFILE")
    return root.is_dir()
