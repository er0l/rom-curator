# Command reference

[Documentation index](README.md) · [Project overview](../README.md)

Run `./romcurator` or `python3 romcurator.py` from the repository root with the
virtual environment active. Without a command, a terminal opens the guided menu;
noninteractive use prints saved status. Bare groups print help without loading
the library. Use `GROUP ACTION --help` for the complete option list.

## Command and option order

```bash
./romcurator --database /tmp/curator.sqlite inventory update --systems snes
./romcurator export plan --device r36s --systems snes,gba
./romcurator import metadata --device odroidgosuper --systems gba --source /media/card/roms
./romcurator export sync --help
```

Global options precede the group. Action options follow the action. Use canonical
system keys, even when NAS/device folders have different names. See
[configuration](CONFIGURATION.md) for `--config`, `--roms`, `--database`,
`--exports`, `--reports`, `--recycle-bin`, `--mappings` and `--profiles`.

| Scope | Syntax |
| --- | --- |
| Device selection for grouped profile/export/import actions | `--device PROFILE` |
| Most system filters | `--systems snes,gba` |
| ZIP compression, deduplication, arcade reporting | `--system gba` (one system) |
| Compatibility import override | `--system psp` (one spreadsheet only) |
| Existing task workflows | `library refresh snes,gba`, `media complete snes,gba` (positional systems) |
| Profile comparison and card review | `inventory compare PROFILE`, `device review PROFILE ...` (positional profile) |
| Incoming metadata | `import metadata --source ROM_ROOT --report NEW_PATH` |
| Outgoing device update | `export sync --dest ROM_ROOT`; ES-DE also supports `--media-dest` and `--gamelists-dest` |

`export sync` does not accept reconciliation/hash-cache flags, `--delete`, or the
manifest tools' year/MAME overrides. Use `import metadata` for incoming data,
`export transfer` for explicit destination deletion, and profile selection rules
for the full outgoing workflow. The [functional guide](CLI.md) explains the order
of inventory, import, enrichment and export.

## Inventory

All parameters, reports, hash semantics and mapping checks are documented in
[Inventory](INVENTORY.md).

| Command | Purpose | Writes |
| --- | --- | --- |
| `inventory status [--systems SYSTEMS] [--json NEW_PATH]` | Read saved catalog totals | Optional new JSON report |
| `inventory scan [--systems SYSTEMS] [--verbose]` | Rebuild file/XML/media observations | SQLite immediately |
| `inventory update [--systems SYSTEMS] [--verbose]` | Incrementally refresh observations | SQLite immediately |
| `inventory verify [--systems SYSTEMS] [--rehash]` | Establish stored-file hashes and game manifests | SQLite immediately |
| `inventory systems` | Discover mapped, absent and unknown folders | None |
| `inventory check [--target TARGET] [--require-present]` | Validate master folder boundaries and target routes | None |
| `inventory compare PROFILE` | Compare discovered systems with a profile | None |
| `inventory mappings [--check-nas]` | Print definitions; optionally check folders | None |
| `inventory details [--systems SYSTEMS] [--reports DIR]` | Detailed legacy ROM-file breakdown | Timestamped report |

`inventory report` is a compatibility alias for `inventory status`.
`inventory details` is the grouped form of the original top-level `report`.

## Import into the master

| Command | Purpose | Writes |
| --- | --- | --- |
| [`import roms`](IMPORT.md) `--source ROM_ROOT --systems SYSTEM --report NEW_PLAN.json` | Audit cartridge payload identity and propose additions/recovery; one mapped system per plan | Payload hash cache and new plan |
| `import roms --plan PLAN.json` | Inspect a saved plan | None |
| `import roms --plan PLAN.json --add-missing --recover-zero-filled --execute` | Apply selected categories from a revalidated plan; either category can be omitted | Master ROMs, recycle copies for recovery, execution journal |
| [`import compare`](ARCHIVE_MAINTENANCE.md#compare-folders) `--source PATH --target PATH` | Compare filenames/sizes; `--verify-size-mismatches` hashes members of same-name, different-size ZIPs | No library writes; optional new `--report` JSON in verification mode |
| [`import metadata`](DEVICE_RECONCILIATION.md) `--device PROFILE [--systems SYSTEMS] [--source PATH]` | Fill missing master metadata/media for verified matching ROMs | Preview may write hash cache and explicit `--report`; `--execute` writes media/XML/backups and outcome report |
| [`import review-deletions`](DEVICE_SYNC.md#import-review-deletions) `--device PROFILE` | Legacy manifest-based review of ROMs missing from a device | Confirmed NAS recycle moves with `--execute` and interactive choices |

ROM payload consolidation supports mapped cartridge systems with declared raw
extensions and payloads up to 64 MiB; disc/folder-based systems are excluded. Metadata import supports
all configured profile systems on local mounted sources. It preserves existing
nonempty values and does not import unmatched ROMs. `--rehash` and
`--no-hash-cache` are mutually exclusive on both import workflows. Plan/report
paths must be new files outside both ROM roots. See the linked guides for limits.

## Export to a device

| Command | Purpose | Writes |
| --- | --- | --- |
| [`export plan`](EXPORTS.md#preview-the-selection) `--device PROFILE` | Preview selection, filters and space estimates from saved inventory | None |
| [`export sync`](WORKFLOWS.md#update-a-device) `--device PROFILE` | Refresh inventory, select games, prepare filtered frontend output and transfer | Inventory/device/receipt with `--execute`; preview uses temporary staging |
| [`export build`](EXPORTS.md#write-a-manifest) `--device PROFILE` | Build legacy local file-list manifests | Manifests with `--execute`; no ROM copies/hardlinks |
| [`export refresh`](EXPORTS.md#refresh-after-changing-a-profile) `--device PROFILE` | Refresh legacy manifests | Manifests with `--execute`; stale-list pruning also requires `--prune --yes` |
| [`export transfer`](DEVICE_SYNC.md#export-transfer) `--device PROFILE` | Transfer an existing legacy manifest | Destination with `--execute`; `--delete` opts into rsync destination deletion |

All accept optional `--systems SYSTEMS`. `export sync` handles the complete
outgoing workflow; build/refresh/transfer are an alternative manifest workflow,
not additional required sync steps. `export plan`, `build` and `refresh` accept
`--from YEAR`, `--to YEAR` and `--mame-versions VERSIONS`. Only build/refresh accept
`--with-metadata`; their flat media/XML export has the limits in [Exports](EXPORTS.md).

## Metadata and scraping

| Command | Purpose | Writes |
| --- | --- | --- |
| [`metadata status`](INVENTORY.md#status-and-reports) | Read saved catalog metadata/media counts | Optional new `--json PATH` report |
| [`metadata audit`](MEDIA.md) | Inspect current local media and XML references | None; `--json` prints JSON to stdout |
| [`metadata compare`](MEDIA.md#compare-and-copy-missing-media) `--source PATH --target PATH [--detail]` | Compare media by relative path/content without a profile | Missing artwork/video/manual copies with `--execute`; existing files, ROMs and gamelists are unchanged |
| [`metadata consolidate-case`](MEDIA_MAINTENANCE.md#metadata-consolidate-case) `--target SYSTEM_DIR` | Keep XML-referenced casing and preserve alternatives under distinct names; block ambiguous ownership | Verified renames and journal with `--execute`; optional new private preview report |
| [`metadata consolidate-scummvm`](MEDIA_MAINTENANCE.md#metadata-consolidate-scummvm) `--target SYSTEM_DIR --report NEW_JSON` | Detect games and plan canonical launcher/XML associations; verify identical folder copies with full data hashes | Apply a freshly revalidated `--plan JSON --execute`; back up launcher/XML originals; game data is retained |
| [`metadata map-media`](MEDIA.md#map-differently-named-media-before-cleanup) `--system SYSTEM --source PATH --target PATH` | Match raw/ZIP cartridge payloads and rescue differently named media before orphan cleanup | Verified copies under NAS ROM stems with `--execute`; originals and XML retained; optional new `--report` JSON |
| [`metadata enrich`](MEDIA.md#gamelistxml-generation) | Refresh inventory, add ROM entries, link local media/cache, then fetch remaining ROMM gaps | Inventory/cache/media/XML/backups with `--execute`; offline preview by default; `--offline` disables provider requests |
| [`metadata refresh`](ROMM_SYNC.md) | Refresh the whole ROMM cache | SQLite immediately; `--reset` clears it first |
| [`metadata cleanup-gamelist`](MEDIA_MAINTENANCE.md#metadata-cleanup-gamelist) `--gamelist PATH` | Consolidate duplicate XML paths; `--conflicts first\|last` resolves conflicts automatically (default: review) | XML/backups with `--execute`; optional new `--review` JSON even in preview |
| [`metadata rename-media`](MEDIA_MAINTENANCE.md#metadata-rename-media) | Align media filenames | Renames with `--execute` |
| [`metadata normalize-media`](MEDIA_MAINTENANCE.md#metadata-normalize-media) | Normalize media folders/names | Moves/renames with `--execute` |
| [`metadata clean-media`](MEDIA_MAINTENANCE.md#metadata-clean-media) | Review existing cleanup heuristics | Recycle moves with `--execute` |
| [`metadata import-arcade`](ARCADE.md) | Import full MAME classification or a `--version` name index | SQLite immediately |
| [`metadata arcade-report`](ARCADE.md) | Summarize cached arcade inventory/classification; optional `--system` | Timestamped report |
| [`metadata import-compat`](COMPATIBILITY.md) `XLSX [XLSX ...]` | Import hardware compatibility spreadsheets | Compatibility YAML immediately |
| [`scrape fetch`](ROMM_MEDIA.md) | Preview, look up or fetch missing media/text; ROMM is the default provider | Media/cache/XML with `--execute`; `--lookup` reads live availability without local writes |
| [`scrape fetch-romm`](MEDIA.md#covers-and-screenshots) | Fetch ROMM media; default types are image/screenshot | Media/cache/XML with `--execute` |

Most local metadata/media actions accept `--systems SYSTEMS`. `metadata refresh`
refreshes the entire ROMM cache and has no system filter. `metadata compare` uses
explicit existing local directories instead of `--systems` or `--device`; its
only action options are `--source`, `--target`, `--detail` and `--execute`.
`metadata map-media` also requires singular `--system` and accepts `--detail`,
`--report NEW_PATH` and `--execute`. Both paths are system directories, rather
than whole ROM roots. It has no inventory, device-profile or provider dependency.
`scrape fetch` and `fetch-romm` also accept `--rom PATH` for one already
inventoried ROM.
`--lookup`, `--provider`, `--limit`, `--refresh` and `--no-gamelist` belong to
`scrape fetch`; they are not options on `fetch-romm`.

## ROM maintenance and curation

| Command | Purpose | Writes |
| --- | --- | --- |
| [`roms zip`](ARCHIVE_MAINTENANCE.md#roms-zip) | Compress eligible raw ROMs; optional `--system` | Archives/recycled originals with `--execute` |
| [`roms dedup`](ARCHIVE_MAINTENANCE.md#roms-dedup) | Select lower-priority title variants; optional `--system` and `--romm-dupes` | Recycle moves with `--execute` |
| [`roms clean-zero`](ARCHIVE_MAINTENANCE.md#roms-clean-zero) `--systems gba` | Freshly verify all-zero GBA payloads; optional `--from-report` import audit candidate list | Verified recycle copies, library removals and result journal with `--execute` |
| [`roms check-zips`](ARCHIVE_MAINTENANCE.md#roms-check-zips) | Check archive members against extension rules | None |
| [`roms playlists`](ARCHIVE_MAINTENANCE.md#roms-playlists) | Generate multi-disc M3U files | Playlists with `--execute` |
| [`roms curate`](CURATION.md) | Report low-value candidates or `--top` rated games | Timestamped report |
| [`roms compare`](ARCHIVE_MAINTENANCE.md#compare-folders) `--source PATH --target PATH` | Filename/size comparison with optional ZIP mismatch verification; also available as `import compare` | No library writes; optional new verification report |
| [`roms check-dat`](ARCADE.md#roms-check-dat--identify-your-romset-version) `FOLDER DAT [DAT ...]` | Compare folder filenames with MAME DAT lists | None |

## Profiles, menu and task workflows

| Command | Purpose | Writes |
| --- | --- | --- |
| [`device list`](PROFILES.md) | List and validate profiles | None |
| `device show --device PROFILE` | Inspect a profile and target aliases | None |
| `device add-systems --device PROFILE --systems SYSTEMS` | Add canonical systems | Profile YAML immediately |
| `device remove-systems --device PROFILE --systems SYSTEMS` | Remove/exclude canonical systems | Profile YAML immediately |
| [`device review`](DEVICE_REVIEW.md) `PROFILE --systems gba --from-report PATH` | Prepare GBA restore/keep-off/variant decisions; use `--review PATH` to reopen | New review JSON by default; selected card copies/state with `--execute` |
| [`status`](WORKFLOWS.md#inspect-readiness) | Saved overview and library/cache/device readiness | None |
| [`menu`](WORKFLOWS.md#guided-menu) | Guided tasks and categorized tool help | Workflow confirmation before applying; reports have their own prompt |
| [`library refresh`](WORKFLOWS.md#refresh-the-library) `[SYSTEMS]` | Inventory then configured ROMM cache refresh | Saved metadata with `--execute`; preview uses temporary SQLite |
| [`media complete`](WORKFLOWS.md#complete-media) `[SYSTEMS]` | Inventory, local linking, downloads, XML and coverage | Inventory/cache/media/XML with `--execute` |

## Compatibility and execution

All original flat command names remain callable. `device sync PROFILE` is the
compatibility form of `export sync --device PROFILE`. Its incoming
`--reconcile` mode corresponds to `import metadata --device PROFILE`, with
`--source` replacing `--dest` and `--report` replacing `--reconcile-report`.
`device review` still takes a positional profile. See the [complete tool
mapping](FEATURE_MAP.md) and `./romcurator --advanced-help` for original names.

Maintenance, ROM import and outgoing transfer workflows preview by default.
Explicit inventory writes, ROMM/classification imports, profile edits and report
generation have their own write behavior as shown above. Preview may still write
a requested report or disposable hash cache. Destination `--delete` removals do
not use the NAS recycle bin. Read each action's help before execution.
