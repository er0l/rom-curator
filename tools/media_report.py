"""Offline media coverage command; never writes the inventory or game files."""

from collections import Counter
import json

from core.media_library import load_library


def parse_media_types(value: str) -> list[str]:
    types = list(dict.fromkeys(item.strip() for item in value.split(",") if item.strip()))
    if not types or set(types) - {"image", "screenshot", "marquee", "video", "manual"}:
        raise ValueError("Media types: image,screenshot,marquee,video,manual")
    return types


def run_media_report(config: dict, mappings: dict, *, systems: list[str] | None,
                     types: list[str], details: bool = False, json_output: bool = False) -> None:
    games, _ = load_library(config, mappings, systems, types)
    summary = {kind: dict(Counter(game.media[kind].status for game in games)) for kind in types}
    result = {
        "games": len(games), "coverage": summary,
        "with_description": sum(bool(game.existing.get("desc")) for game in games),
        "broken_references": sum(bool(state.broken_reference) for game in games for state in game.media.values()),
        "entries": [{"rom": game.relative_path, "media": {
            kind: {"status": state.status, "path": state.path, "broken_reference": state.broken_reference}
            for kind, state in game.media.items()
        }} for game in games],
    }
    if json_output:
        print(json.dumps(result, indent=2))
        return
    print(f"Local media coverage: {len(games)} live inventoried games")
    for kind, counts in summary.items():
        print(f"  {kind}: " + ", ".join(f"{status}={counts.get(status, 0)}" for status in ("linked", "unlinked", "missing", "invalid", "ambiguous")))
    print(f"Descriptions in gamelist: {result['with_description']}; broken media references: {result['broken_references']}")
    if details:
        for entry in result["entries"]:
            print(entry["rom"])
            for kind, state in entry["media"].items():
                print(f"  {kind}: {state['status']} {state['path'] or ''}")
                if state["broken_reference"]:
                    print(f"    broken reference: {state['broken_reference']}")
