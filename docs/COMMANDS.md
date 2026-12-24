# Command reference

[Documentation index](README.md) · [Project overview](../README.md)

All commands start with `python3 romcurator.py`. Use `--help` after a command for
its complete argument list. The links below explain the workflows and examples.

Start with the [functional command guide](CLI.md). Bare `inventory`, `import`,
`export`, `metadata`, `device`, `scrape` or `roms` prints that group's help;
`GROUP ACTION --help` lists supported parameters without starting work.

| Task | Command |
| --- | --- |
| Inspect the saved catalog | `inventory status --systems gba` |
| Compare incoming and master folders | `import compare --source PATH --target PATH` |
| Import missing metadata/media for matching ROMs | `import metadata --device PROFILE --systems gba --source PATH` |
| Preview device selection | `export plan --device PROFILE --systems gba` |
| Export the selection and frontend files | `export sync --device PROFILE --systems gba --dest PATH` |
| Link local media and fill remaining ROMM gaps | `metadata enrich --systems gba` |
| Look up missing resources | `scrape fetch --systems gba --lookup` |
| Inspect duplicate ROM candidates | `roms dedup --system gba` |

ROM copying from arbitrary incoming folders and profile-free exports are not
implemented by the command remapping. See the guide for current limits and
write behavior. All original commands below remain compatibility routes.

Bare `inventory` shows usage and examples. Use `inventory ACTION --help` for
supported parameters. The master catalog commands are `inventory status`, `scan`, `update`, `verify`, `report` (alias for `status`),
`systems`, `check`, and `compare PROFILE`. They share the configured SQLite
inventory database; scan/update/verify update index metadata, never ROM files.
MAME classification is also available as `metadata import-arcade`.
See [master catalog contents and commands](MASTER_CATALOG.md).

## Everyday workflows

| Command | Purpose | Writes |
| --- | --- | --- |
| [`status`](WORKFLOWS.md#inspect-readiness) | Show saved inventory overview and library/cache/device readiness | None |
| [`menu`](WORKFLOWS.md#guided-menu) | Guided task selection; also opens when run without arguments in a terminal | Only after confirmation; reports have their own prompt |
| [`library`](WORKFLOWS.md#refresh-the-library) `refresh [SYSTEMS]` | Refresh inventory and configured ROMM cache in order | Saved metadata with `--execute`; preview uses temporary SQLite |
| [`media`](WORKFLOWS.md#complete-media) `complete [SYSTEMS]` | Inventory, local linking, ROMM downloads, XML and final coverage | Inventory/media/cache/XML with `--execute` |
| [`device`](DEVICE_REVIEW.md) `review PROFILE` | Review missing GBA ROMs and variants; restore or keep off one card | New review JSON by default; selected card copies/state with `--execute`; no NAS removals |
| [`device`](WORKFLOWS.md#update-a-device) `sync PROFILE` | Inventory, selection, frontend output and transfer | Inventory/device/receipt with `--execute`; reconciliation previews write a local hash cache unless `--no-hash-cache`; `--rehash` forces fresh payload reads |

Use `./romcurator --advanced-help` to list the individual tools below.
They are also grouped under Menu > All tools by function. See the
[feature map](FEATURE_MAP.md) for coverage and remaining guided forms.

## Inventory, systems and profiles

| Command | Purpose | Writes |
| --- | --- | --- |
| [`inventory`](INVENTORY.md) | Show help; use `status` for saved catalog or `scan`/`update` to refresh, optionally scoped with `--systems` | None for status; SQLite for scan/update |
| [`report`](INVENTORY.md) | Print library statistics | Timestamped report |
| [`mappings`](SYSTEMS.md) | Print mappings; `--check-nas` checks actual folders and target naming; `--target unofficialos` selects another layout | None |
| [`scan-systems`](SYSTEMS.md) | Discover folders not covered by the mappings | None; prints discovery results |
| [`compare-systems`](SYSTEMS.md) | Compare inventory systems with a profile | None |
| [`folder-check`](SYSTEMS.md) | Compare filenames and sizes across two folders | None |
| [`profiles`](PROFILES.md) | List and validate profiles | None |
| [`profile`](PROFILES.md) | Inspect a profile and target aliases | None |
| [`profile-add`](PROFILES.md) | Add canonical systems to a profile | Profile YAML immediately |
| [`profile-remove`](PROFILES.md) | Remove/exclude systems in a profile | Profile YAML immediately |

## Selection and device transfer

| Command | Purpose | Writes |
| --- | --- | --- |
| [`explain`](EXPORTS.md) | Preview selection and filter reasons | None |
| [`build`](EXPORTS.md) | Generate a profile's export file lists | Manifests with `--execute` |
| [`sync`](EXPORTS.md) | Refresh manifests; optionally prune stale system lists | Manifests with `--execute`; prune also requires `--yes` |
| [`rom-rsync`](DEVICE_SYNC.md) | Copy NAS files to a device using a manifest | Destination with `--execute`; `--delete` opts into destination cleanup |
| [`nas-curate`](DEVICE_SYNC.md) | Review NAS games removed from a device | NAS recycle moves with `--execute` and interactive choices |

## Metadata and media

| Command | Purpose | Writes |
| --- | --- | --- |
| [`romm-sync`](ROMM_SYNC.md) | Refresh cached ROMM metadata | SQLite cache; `--reset` clears it first |
| [`media-report`](MEDIA.md) | Audit local media and XML references | None; `--json` prints JSON |
| [`scrape-media`](MEDIA.md) | Plan or fetch missing media, using ROMM by default | Media/cache/XML with `--execute`; `--lookup` only checks availability |
| [`fetch-media`](MEDIA.md#covers-and-screenshots) | Fetch ROMM covers/screenshots or explicit types | Media/cache/XML with `--execute` |
| [`cleanup-gamelist`](MEDIA_MAINTENANCE.md#cleanup-gamelist) | Consolidate duplicate XML entries; review conflicting values | XML/backups with `--execute`; optional review JSON |
| [`gen-gamelist`](MEDIA.md#gamelistxml-generation) | Refresh inventory, add ROM entries, link local media/cache, then fetch missing ROMM media/text | Inventory/cache/media/XML/backups with `--execute`; `--offline` disables ROMM |
| [`rename-media`](MEDIA_MAINTENANCE.md) | Align media names with ROM filenames | Renames with `--execute` |
| [`normalize-media`](MEDIA_MAINTENANCE.md) | Normalize supported media naming conventions | Renames with `--execute` |
| [`clean-media`](MEDIA_MAINTENANCE.md) | Preview/recycle media using existing cleanup heuristics | Recycle moves with `--execute` |

## Archives, arcade and curation

| Command | Purpose | Writes |
| --- | --- | --- |
| [`zip-roms`](ARCHIVE_MAINTENANCE.md) | Compress eligible raw ROMs | Archives and recycled originals with `--execute` |
| [`dedup-roms`](ARCHIVE_MAINTENANCE.md) | Select duplicate title variants for recycling | Recycle moves with `--execute` |
| [`zip-check`](ARCHIVE_MAINTENANCE.md) | Check ZIP contents against system rules | None |
| [`gen-m3u`](ARCHIVE_MAINTENANCE.md) | Generate multi-disc playlists | Playlists with `--execute` |
| [`arcade-import`](ARCADE.md) | Import MAME XML/DAT classification | SQLite arcade metadata |
| [`arcade-analyze`](ARCADE.md) | Summarize arcade inventory and classification | Timestamped report |
| [`dat-check`](ARCADE.md) | Compare a ROM folder with DAT machine lists | None |
| [`compat-import`](COMPATIBILITY.md) | Import compatibility spreadsheets | Compatibility YAML |
| [`curate-report`](CURATION.md) | Report low-value candidates or top-rated games | Timestamped report |

## Global options and execution

Global path overrides precede the command:

```bash
python3 romcurator.py --roms /mnt/storage/roms --database /tmp/curator.sqlite inventory update --systems snes
python3 romcurator.py gen-gamelist --help
```

Use `--config`, `--roms`, `--database`, `--exports`, `--reports`, `--recycle-bin`,
`--mappings` or `--profiles` as described in [configuration](CONFIGURATION.md).
Most system filters use `--systems snes,gba`; `dedup-roms` and `arcade-analyze`
use singular `--system`. Check the linked guide for each command.

Dry-run defaults apply to maintenance, export and transfer actions. Inventory,
imports, profile edits and report generation write their documented outputs
without `--execute`. Do not infer write behavior from another command.

`device sync --reconcile --systems SYSTEM,...` is the incoming-only mode for all
profile systems (omit `--systems` for all present). It verifies ROM identities, fills missing NAS metadata/media on `--execute` and saves
a change report. An explicit `--reconcile-report PATH` also saves a preview report.
Device files, ROMs and deletion decisions are unchanged. See [reconciliation](DEVICE_RECONCILIATION.md).
Add `--verbose` to print each checked game, proposed changes, retained/skipped
items and completed imports as reconciliation runs.
