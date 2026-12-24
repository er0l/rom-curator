# Feature map and guided-interface coverage

[Documentation index](README.md) · [Everyday workflows](WORKFLOWS.md) · [All commands](COMMANDS.md)

All 32 original commands are retained and mapped below. Open **Menu > All tools
by function** to find them by purpose and display their help. The reference
never executes a tool. CLI access remains available through the original command.

Coverage describes the ordinary task, not every flag:

- **Workflow**: handled by a task-level workflow; specialist overrides may remain advanced.
- **Menu**: a guided execution path exists, with confirmation before writes.
- **Preview only**: available for guided inspection; execution remains advanced.
- **Advanced**: categorized reference/help and CLI access; no complete guided execution form yet.

The startup/status report is a compact read-only overview. Full inventory reports
are available through Maintenance; curation and arcade reports remain advanced.
No capabilities have been removed, but guided coverage is not yet complete.

| Area | Tool | Coverage | Everyday route or remaining gap |
| --- | --- | --- | --- |
| Library and reports | `inventory` | Workflow | inventory shows help; inventory status/scan/update/verify; systems/check/compare |
| Library and reports | `report` | Menu | inventory report for the master catalog; legacy report retains the detailed ROM breakdown |
| Library and reports | `curate-report` | Advanced | Original CLI; no guided curation-report form yet |
| Library and reports | `romm-sync` | Workflow | library refresh |
| Systems and device settings | `mappings` | Advanced | inventory check; original mappings flags remain available |
| Systems and device settings | `scan-systems` | Advanced | inventory systems |
| Systems and device settings | `compare-systems` | Advanced | inventory compare PROFILE |
| Systems and device settings | `profiles` | Advanced | Status shows validation and destinations; full profile list remains advanced |
| Systems and device settings | `profile` | Advanced | Original CLI; no guided profile inspector yet |
| Systems and device settings | `profile-add` | Advanced | Original CLI; no guided profile editor yet |
| Systems and device settings | `profile-remove` | Advanced | Original CLI; no guided profile editor yet |
| Game media | `media-report` | Workflow | media complete preview; detailed/JSON reports remain advanced |
| Game media | `scrape-media` | Workflow | media complete; optional direct ScreenScraper flags remain advanced |
| Game media | `fetch-media` | Workflow | media complete --types image,screenshot |
| Game media | `cleanup-gamelist` | Advanced | Original CLI; preview and review JSON before applying |
| Game media | `gen-gamelist` | Workflow | Same local-first pipeline as system-wide media complete; --offline disables ROMM |
| Game media | `rename-media` | Advanced | Original CLI; no guided renaming form yet |
| Game media | `normalize-media` | Advanced | Original CLI; no guided normalization form yet |
| Game media | `clean-media` | Preview only | Maintenance > orphan media cleanup; execution remains advanced pending ownership hardening |
| Device selections and transfer | `explain` | Workflow | device sync preview; detailed filter breakdown remains advanced |
| Device selections and transfer | `build` | Workflow | device sync prepares its own manifest; legacy export controls remain advanced |
| Device selections and transfer | `sync` | Workflow | device sync prepares a fresh temporary plan; legacy manifest pruning remains advanced |
| Device selections and transfer | `rom-rsync` | Workflow | device sync; destructive destination mirroring remains advanced |
| Device selections and transfer | `nas-curate` | Advanced | Original CLI using legacy manifests; workflow transfer receipts are not yet integrated |
| Archive tools | `zip-roms` | Menu | Maintenance > ROM compression |
| Archive tools | `dedup-roms` | Menu | Maintenance > ROM deduplication; ROMM cross-title options remain advanced |
| Archive tools | `zip-check` | Advanced | Original CLI; no guided ZIP inspection form yet |
| Archive tools | `gen-m3u` | Menu | Maintenance > multi-disc playlists |
| Archive tools | `folder-check` | Advanced | Original CLI; no guided folder comparison form yet |
| Arcade and compatibility | `arcade-import` | Advanced | metadata import-arcade; original command remains an alias |
| Arcade and compatibility | `arcade-analyze` | Advanced | Original CLI; no guided analysis form yet |
| Arcade and compatibility | `dat-check` | Advanced | Original CLI; no guided DAT comparison form yet |
| Arcade and compatibility | `compat-import` | Advanced | Original CLI; no guided compatibility import form yet |

This table is generated from [the menu catalog](../core/tool_catalog.py). A regression
check compares that catalog with the parser, so an unmapped original command fails validation.
