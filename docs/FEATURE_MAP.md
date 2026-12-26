# Feature map and guided-interface coverage

[Documentation index](README.md) · [Everyday workflows](WORKFLOWS.md) · [All commands](COMMANDS.md)

All 32 original commands are retained and mapped below. Open **Menu > All tools
by function** to find them by purpose and display their help. The reference
never executes a tool. Every original tool also has a functional CLI route below;
the original command remains available. See [functional commands](CLI.md) for
group help, parameters and the consolidation workflow.

The additional [`import roms`](IMPORT.md) CLI workflow audits mapped cartridge payloads and
applies explicitly selected additions or zero-filled master recovery from a saved
plan, one system at a time (including GBC, GB, GBA, Game Gear, NES and SNES).
It is not yet exposed through the guided menu.

[`roms clean-zero --systems gba`](ARCHIVE_MAINTENANCE.md#roms-clean-zero)
freshly verifies and recycles entirely zero-filled GBA payloads with `--execute`.
It can reuse candidate paths from an `import roms` audit with `--from-report`;
the CLI action has no guided menu form.

[`metadata compare --source PATH --target PATH`](MEDIA.md#compare-and-copy-missing-media)
compares artwork, videos and manuals without a profile and copies missing files
with `--execute`. ROMs, XML generation and existing target files remain separate.
This additional action is available through the CLI; it has no guided menu form.

[`metadata consolidate-case --target SYSTEM_DIR`](MEDIA_MAINTENANCE.md#metadata-consolidate-case)
resolves case-only media collisions by keeping referenced filenames and renaming
unreferenced alternatives with `--execute`. It preserves all media bytes and XML
links; ambiguous ownership is blocked. It has no guided menu form.

[`metadata consolidate-scummvm`](MEDIA_MAINTENANCE.md#metadata-consolidate-scummvm)
detects ScummVM games, verifies identical folder copies, and saves a launcher/XML
consolidation plan. Execution revalidates the plan, backs up originals and writes
a manifest used by enrichment and media coverage. Game data is retained. This
command is available through the CLI; it has no guided menu form.

[`metadata map-media --system SYSTEM --source PATH --target PATH`](MEDIA.md#map-differently-named-media-before-cleanup)
rescues differently named cartridge media using verified raw/ZIP payload matches.
Execution creates canonical copies and keeps originals for separate review and
cleanup. This additional action also has no guided menu form.

The full outgoing workflow is `export sync --device PROFILE`; incoming
metadata/media uses `import metadata --device PROFILE --source PATH`. These
aliases replace the everyday `device sync PROFILE` / `--reconcile` forms in the
task guides. `export build`, `refresh` and `transfer` remain the separate legacy
manifest workflow. `device review PROFILE` keeps its positional profile argument.
See [the command reference](COMMANDS.md) for option ordering and write behavior.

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
| Library and reports | `inventory` | Workflow | `inventory` shows help; use `inventory status`, `scan`, `update`, `verify`, `systems`, `check` or `compare` |
| Library and reports | `report` | Menu | `inventory details` |
| Library and reports | `curate-report` | Advanced | `roms curate` |
| Library and reports | `romm-sync` | Workflow | `metadata refresh` |
| Systems and device settings | `mappings` | Advanced | `inventory mappings` |
| Systems and device settings | `scan-systems` | Advanced | `inventory systems` |
| Systems and device settings | `compare-systems` | Advanced | `inventory compare PROFILE` |
| Systems and device settings | `profiles` | Advanced | `device list` |
| Systems and device settings | `profile` | Advanced | `device show --device PROFILE` |
| Systems and device settings | `profile-add` | Advanced | `device add-systems --device PROFILE --systems SYSTEMS` |
| Systems and device settings | `profile-remove` | Advanced | `device remove-systems --device PROFILE --systems SYSTEMS` |
| Game media | `media-report` | Workflow | `metadata audit` |
| Game media | `scrape-media` | Workflow | `scrape fetch` |
| Game media | `fetch-media` | Workflow | `scrape fetch-romm` |
| Game media | `cleanup-gamelist` | Advanced | `metadata cleanup-gamelist` |
| Game media | `gen-gamelist` | Workflow | `metadata enrich` |
| Game media | `rename-media` | Advanced | `metadata rename-media` |
| Game media | `normalize-media` | Advanced | `metadata normalize-media` |
| Game media | `clean-media` | Preview only | `metadata clean-media` |
| Device selections and transfer | `explain` | Workflow | `export plan --device PROFILE` |
| Device selections and transfer | `build` | Workflow | `export build --device PROFILE` |
| Device selections and transfer | `sync` | Workflow | `export refresh --device PROFILE` |
| Device selections and transfer | `rom-rsync` | Workflow | `export transfer --device PROFILE` |
| Device selections and transfer | `nas-curate` | Advanced | `import review-deletions --device PROFILE` |
| Archive tools | `zip-roms` | Menu | `roms zip` |
| Archive tools | `dedup-roms` | Menu | `roms dedup` |
| Archive tools | `zip-check` | Advanced | `roms check-zips` |
| Archive tools | `gen-m3u` | Menu | `roms playlists` |
| Archive tools | `folder-check` | Advanced | `roms compare --source PATH --target PATH` |
| Arcade and compatibility | `arcade-import` | Advanced | `metadata import-arcade` |
| Arcade and compatibility | `arcade-analyze` | Advanced | `metadata arcade-report` |
| Arcade and compatibility | `dat-check` | Advanced | `roms check-dat` |
| Arcade and compatibility | `compat-import` | Advanced | `metadata import-compat` |
