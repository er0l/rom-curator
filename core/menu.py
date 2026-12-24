"""Small guided terminal interface over the same task workflows as the CLI."""

from __future__ import annotations

from pathlib import Path
import json
import sys

from core.workflows import complete_media, configured, definitions, refresh_library, show_status, sync_device


def _systems(value: str) -> list[str] | None:
    return [part.strip() for part in value.split(",") if part.strip()] or None


def run_menu(config: dict) -> int:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("The guided menu needs a terminal. Use --help for scriptable workflows.")
        return 1
    config = configured(config)
    print("ROM Curator — guided workflows")
    try:
        show_status(config)
    except (OSError, ValueError) as exc:
        print(f"Startup overview unavailable: {exc}")
    while True:
        print("\n1  Inspect library and device readiness\n2  Refresh the library\n3  Complete game media\n4  Prepare or update a device\n5  Maintenance toolbox\n6  All tools by function (reference)\n0  Exit")
        try:
            choice = input("Choose [0]: ").strip()
            if choice in ("", "0", "q", "quit"):
                return 0
            if choice == "1":
                show_status(config)
                continue
            if choice == "5":
                _maintenance(config)
                continue
            if choice == "6":
                _tool_reference()
                continue
            if choice not in ("2", "3", "4"):
                print("Choose a number from the menu.")
                continue
            mappings, _ = definitions(config)
            root = Path(config["paths"]["roms"])
            present = sorted(key for key, meta in mappings.items() if (root / meta["nas"]).is_dir())
            print("Present systems: " + ", ".join(present))
            if choice == "4":
                from core.profiles import load_profiles
                profiles = load_profiles(config["paths"]["profiles"])
                print("Devices: " + ", ".join(sorted(profiles)))
                name = input("Device profile (blank to cancel): ").strip()
                if not name:
                    continue
                operation = input("Operation: 1 update device, 2 import metadata/media from device, 3 review GBA decisions [1]: ").strip() or "1"
                if operation not in ('1', '2', '3'):
                    print('Choose a displayed operation.')
                    continue
                reconcile = operation == '2'
                options = {"systems": ["gba"] if operation == '3' else _systems(input("Systems [all present profile systems]: "))}
                options["dest"] = input("ROM destination [saved profile destination]: ").strip() or None
                if operation == '3':
                    from core.device_review import run_review
                    path = input('Review or reconciliation JSON path [cancel]: ').strip()
                    if not path:
                        continue
                    source = json.loads(Path(path).expanduser().read_text())
                    arguments = {'review_path' if source.get('mode') == 'gba-device-review' else 'from_report': path}
                    result = run_review(config, name, dest=options['dest'], interactive=True, **arguments)
                    if any(row['decision'] != 'undecided' for row in result['items']):
                        if input('Type execute to apply the selected decisions [cancel]: ').strip().lower() == 'execute':
                            run_review(config, name, dest=options['dest'], review_path=result['output_path'], execute=True)
                    else:
                        print('Review saved; all items remain undecided.')
                    continue
                frontend = (profiles.get(name) or {}).get("frontend") or {}
                if not reconcile and frontend.get("kind", "es-de" if (profiles.get(name) or {}).get("target") == "emudeck" else "emulationstation") == "es-de":
                    options["media_dest"] = input("ES-DE downloaded_media root [saved profile destination]: ").strip() or None
                    options["gamelists_dest"] = input("ES-DE gamelists root [saved profile destination]: ").strip() or None
                if reconcile:
                    from core.device_reconcile import run_reconciliation
                    action = lambda execute: run_reconciliation(config, name, execute=execute, **options)
                else:
                    action = lambda execute: sync_device(config, name, execute=execute, **options)
            else:
                systems = _systems(input("Systems, comma-separated [all present]: "))
                offline = input("Use ROMM if configured? [Y/n]: ").strip().lower() == "n"
                if choice == "2":
                    action = lambda execute: refresh_library(config, systems, execute=execute, offline=offline)
                else:
                    rom = input("One ROM path [all ROMs in scope]: ").strip() or None
                    action = lambda execute: complete_media(config, systems, rom=rom, execute=execute, offline=offline)
            print("\nReview the preview before applying it:")
            if not action(False):
                print("Preview found problems. Resolve them before executing.")
                continue
            if input("Type execute to apply this workflow [cancel]: ").strip().lower() == "execute":
                if not action(True):
                    print("Workflow finished with items that need attention.")
            else:
                print("Cancelled; no changes applied.")
        except (EOFError, KeyboardInterrupt):
            print("\nStopped. Completed actions are retained; rerun the workflow to retry remaining work.")
            return 0
        except Exception as exc:
            print(f"Cannot continue: {exc}")


def _maintenance(config: dict) -> None:
    print("\nMaintenance toolbox\n1  Inspect inventory report\n2  Preview orphan media cleanup\n3  Preview ROM deduplication\n4  Preview ROM compression\n5  Preview multi-disc playlists\n0  Back")
    choice = input("Choose [0]: ").strip()
    if choice in ("", "0"):
        return
    if choice not in ("1", "2", "3", "4", "5"):
        print("Specialist DAT/compatibility imports and all individual tools: ./romcurator --advanced-help")
        return
    from core.workflows import scope, working_database
    mappings, _ = definitions(config)
    systems = scope(config, mappings, _systems(input("Systems [all present]: ")))
    # Refresh only a disposable index for previews; never base removals on a stale index.
    def action(execute: bool) -> None:
        from core.inventory import run_inventory
        with working_database(config, execute=execute) as working:
            run_inventory(working, systems=systems, mappings=mappings, display_database=False)
            if choice == "1":
                from core.reporting import run_report
                run_report(working, mappings=mappings, systems=systems)
            elif choice == "2":
                from tools.clean_media import run_clean_media
                run_clean_media(working, systems=systems, execute=execute, mappings=mappings)
            elif choice == "3":
                from tools.dedup_roms import run_dedup_roms
                for system in systems:
                    run_dedup_roms(working, system=system, execute=execute, mappings=mappings)
            elif choice == "4":
                from tools.zip_roms import run_zip_roms
                for system in systems:
                    run_zip_roms(working, system=system, execute=execute)
            else:
                from tools.gen_m3u import run_gen_m3u
                run_gen_m3u(working, systems=systems, execute=execute, mappings=mappings)
    if choice == "1":
        print("This writes a timestamped report to the configured reports folder.")
        if input("Write report? [y/N]: ").strip().lower() == "y":
            action(False)
        return
    action(False)
    if choice == "2":
        print("Cleanup uses legacy filename heuristics. This menu only previews it. Review media-report and XML ownership before using the advanced clean-media tool.")
        return
    if input("Type execute to apply these maintenance actions [cancel]: ").strip().lower() == "execute":
        action(True)


def _tool_reference() -> None:
    """Make every retained tool discoverable without running an advanced action."""
    import argparse
    from core.tool_catalog import TOOL_GROUPS
    from romcurator import build_parser

    groups = list(TOOL_GROUPS.items())
    while True:
        print("\nAll tools by function — reference only; selecting a tool displays help")
        for number, (label, _) in enumerate(groups, 1):
            print(f"{number}  {label}")
        print("0  Back")
        value = input("Category [0]: ").strip()
        if value in ("", "0"):
            return
        if not value.isdigit() or not 1 <= int(value) <= len(groups):
            print("Choose a listed category.")
            continue
        label, tools = groups[int(value) - 1]
        print(f"\n{label}")
        for number, tool in enumerate(tools, 1):
            print(f"{number}  {tool.command}: {tool.description} [{tool.coverage}]")
        value = input("Tool for help [0: categories]: ").strip()
        if value in ("", "0"):
            continue
        if not value.isdigit() or not 1 <= int(value) <= len(tools):
            print("Choose a listed tool.")
            continue
        tool = tools[int(value) - 1]
        print(f"\nCoverage: {tool.coverage}\n{tool.route}\n")
        parser = build_parser()
        commands = next(action for action in parser._actions if isinstance(action, argparse._SubParsersAction))
        commands.choices[tool.command].print_help()
        print(f"Advanced invocation: ./romcurator {tool.command} [arguments]")
