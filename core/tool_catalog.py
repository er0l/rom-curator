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
        Tool("inventory", "Show saved master catalog; explicitly scan/update/verify", "inventory shows report; inventory scan/update/verify; systems/check/compare", "Workflow"),
        Tool("report", "Inventory totals and detailed breakdowns", "inventory report for the master catalog; legacy report retains the detailed ROM breakdown", "Menu"),
        Tool("curate-report", "Low-value candidates and top-rated games", "Original CLI; no guided curation-report form yet"),
        Tool("romm-sync", "Import cached ROMM metadata", "library refresh", "Workflow"),
    ),
    "Systems and device settings": (
        Tool("mappings", "System mappings and NAS folder validation", "inventory check; original mappings flags remain available"),
        Tool("scan-systems", "Discover known, missing and unknown folders", "inventory systems"),
        Tool("compare-systems", "Compare library systems with a profile", "inventory compare PROFILE"),
        Tool("profiles", "List and validate device profiles", "Status shows validation and destinations; full profile list remains advanced"),
        Tool("profile", "Inspect one device profile", "Original CLI; no guided profile inspector yet"),
        Tool("profile-add", "Add systems to a saved profile", "Original CLI; no guided profile editor yet"),
        Tool("profile-remove", "Remove systems from a saved profile", "Original CLI; no guided profile editor yet"),
    ),
    "Game media": (
        Tool("media-report", "Audit local media and XML references", "media complete preview; detailed/JSON reports remain advanced", "Workflow"),
        Tool("scrape-media", "Fetch missing media and update XML", "media complete; optional direct ScreenScraper flags remain advanced", "Workflow"),
        Tool("fetch-media", "Fetch covers, screenshots or selected media types", "media complete --types image,screenshot", "Workflow"),
        Tool("cleanup-gamelist", "Consolidate duplicate XML game entries with explicit conflict review", "Original CLI; preview and review JSON before applying"),
        Tool("gen-gamelist", "Add ROM entries, resolve local assets/cache, then fetch remaining ROMM media/text", "Same local-first pipeline as system-wide media complete; --offline disables ROMM", "Workflow"),
        Tool("rename-media", "Match old media names to ROM names", "Original CLI; no guided renaming form yet"),
        Tool("normalize-media", "Convert media folder/naming conventions", "Original CLI; no guided normalization form yet"),
        Tool("clean-media", "Preview or recycle orphan/superseded media", "Maintenance > orphan media cleanup; execution remains advanced pending ownership hardening", "Preview only"),
    ),
    "Device selections and transfer": (
        Tool("explain", "Explain profile selection and filter reasons", "device sync preview; detailed filter breakdown remains advanced", "Workflow"),
        Tool("build", "Build a selection manifest", "device sync prepares its own manifest; legacy export controls remain advanced", "Workflow"),
        Tool("sync", "Refresh/prune legacy manifest files", "device sync prepares a fresh temporary plan; legacy manifest pruning remains advanced", "Workflow"),
        Tool("rom-rsync", "Transfer a selection to a device", "device sync; destructive destination mirroring remains advanced", "Workflow"),
        Tool("nas-curate", "Review device deletions for NAS recycling", "Original CLI using legacy manifests; workflow transfer receipts are not yet integrated"),
    ),
    "Archive tools": (
        Tool("zip-roms", "Compress eligible raw ROMs", "Maintenance > ROM compression", "Menu"),
        Tool("dedup-roms", "Review and recycle duplicate title variants", "Maintenance > ROM deduplication; ROMM cross-title options remain advanced", "Menu"),
        Tool("zip-check", "Check ZIP contents against system extension rules", "Original CLI; no guided ZIP inspection form yet"),
        Tool("gen-m3u", "Generate multi-disc playlists", "Maintenance > multi-disc playlists", "Menu"),
        Tool("folder-check", "Compare filenames and sizes across folders", "Original CLI; no guided folder comparison form yet"),
    ),
    "Arcade and compatibility": (
        Tool("arcade-import", "Import MAME XML/DAT classification", "metadata import-arcade; original command remains an alias"),
        Tool("arcade-analyze", "Report arcade classification and controls", "Original CLI; no guided analysis form yet"),
        Tool("dat-check", "Compare a ROM folder with MAME DATs", "Original CLI; no guided DAT comparison form yet"),
        Tool("compat-import", "Import hardware compatibility spreadsheets", "Original CLI; no guided compatibility import form yet"),
    ),
}


def coverage_markdown() -> str:
    """Generate the command-by-command audit from the menu's own catalog."""
    lines = ["| Area | Tool | Coverage | Everyday route or remaining gap |",
             "| --- | --- | --- | --- |"]
    for area, tools in TOOL_GROUPS.items():
        lines.extend(f"| {area} | `{tool.command}` | {tool.coverage} | {tool.route} |" for tool in tools)
    return "\n".join(lines) + "\n"
