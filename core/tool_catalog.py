"""Functional map of every original CLI tool and its everyday-workflow equivalent."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Tool:
    command: str
    description: str
    route: str
    coverage: str = "Advanced"


# Advanced means available in the categorized reference and original CLI, but
# without a guided execution form. Workflow means the ordinary task is covered;
# specialist flags remain on the individual command.
TOOL_GROUPS: dict[str, tuple[Tool, ...]] = {
    "Library and reports": (
        Tool("inventory", "Inspect and maintain the master catalog", "inventory shows help; inventory status/scan/update/verify; systems/check/compare", "Workflow"),
        Tool("report", "Inventory totals and detailed breakdowns", 'inventory details', "Menu"),
        Tool("curate-report", "Low-value candidates and top-rated games", 'roms curate'),
        Tool("romm-sync", "Import cached ROMM metadata", 'metadata refresh', "Workflow"),
    ),
    "Systems and device settings": (
        Tool("mappings", "System mappings and NAS folder validation", 'inventory mappings'),
        Tool("scan-systems", "Discover known, missing and unknown folders", 'inventory systems'),
        Tool("compare-systems", "Compare library systems with a profile", 'inventory compare PROFILE'),
        Tool("profiles", "List and validate device profiles", 'device list'),
        Tool("profile", "Inspect one device profile", 'device show --device PROFILE'),
        Tool("profile-add", "Add systems to a saved profile", 'device add-systems --device PROFILE --systems SYSTEMS'),
        Tool("profile-remove", "Remove systems from a saved profile", 'device remove-systems --device PROFILE --systems SYSTEMS'),
    ),
    "Game media": (
        Tool("media-report", "Audit local media and XML references", 'metadata audit', "Workflow"),
        Tool("scrape-media", "Fetch missing media and update XML", 'scrape fetch', "Workflow"),
        Tool("fetch-media", "Fetch covers, screenshots or selected media types", 'scrape fetch-romm', "Workflow"),
        Tool("cleanup-gamelist", "Consolidate duplicate XML game entries with explicit conflict review", 'metadata cleanup-gamelist'),
        Tool("gen-gamelist", "Add ROM entries, resolve local assets/cache, then fetch remaining ROMM media/text", 'metadata enrich', "Workflow"),
        Tool("rename-media", "Match old media names to ROM names", 'metadata rename-media'),
        Tool("normalize-media", "Convert media folder/naming conventions", 'metadata normalize-media'),
        Tool("clean-media", "Preview or recycle orphan/superseded media", 'metadata clean-media', "Preview only"),
    ),
    "Device selections and transfer": (
        Tool("explain", "Explain profile selection and filter reasons", 'export plan --device PROFILE', "Workflow"),
        Tool("build", "Build a selection manifest", 'export build --device PROFILE', "Workflow"),
        Tool("sync", "Refresh/prune legacy manifest files", 'export refresh --device PROFILE', "Workflow"),
        Tool("rom-rsync", "Transfer a selection to a device", 'export transfer --device PROFILE', "Workflow"),
        Tool("nas-curate", "Review device deletions for NAS recycling", 'import review-deletions --device PROFILE'),
    ),
    "Archive tools": (
        Tool("zip-roms", "Compress eligible raw ROMs", 'roms zip', "Menu"),
        Tool("dedup-roms", "Review and recycle duplicate title variants", 'roms dedup', "Menu"),
        Tool("zip-check", "Check ZIP contents against system extension rules", 'roms check-zips'),
        Tool("gen-m3u", "Generate multi-disc playlists", 'roms playlists', "Menu"),
        Tool("folder-check", "Compare filenames and sizes across folders", 'roms compare --source PATH --target PATH'),
    ),
    "Arcade and compatibility": (
        Tool("arcade-import", "Import MAME XML/DAT classification", 'metadata import-arcade'),
        Tool("arcade-analyze", "Report arcade classification and controls", 'metadata arcade-report'),
        Tool("dat-check", "Compare a ROM folder with MAME DATs", 'roms check-dat'),
        Tool("compat-import", "Import hardware compatibility spreadsheets", 'metadata import-compat'),
    ),
}


def coverage_markdown() -> str:
    """Generate the command-by-command audit from the menu's own catalog."""
    lines = ["| Area | Tool | Coverage | Everyday route or remaining gap |",
             "| --- | --- | --- | --- |"]
    for area, tools in TOOL_GROUPS.items():
        lines.extend(f"| {area} | `{tool.command}` | {tool.coverage} | {tool.route} |" for tool in tools)
    return "\n".join(lines) + "\n"
