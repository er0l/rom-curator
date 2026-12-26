# Functional commands

[Documentation index](README.md) · [Complete tool map](FEATURE_MAP.md)

The configured master library is the source of truth. ROMs and scraped metadata
are in scope; BIOS, saves and play history remain separate.

Every command group shows help when typed alone. An action followed by `--help`
lists its supported parameters. Help does not load the library or start work:

```bash
./romcurator inventory
./romcurator import
./romcurator export sync --help
./romcurator metadata enrich --help
```

| Group | Actions | Purpose |
| --- | --- | --- |
| `inventory` | `status` (`report` alias), `scan`, `update`, `verify`, `systems`, `check`, `compare`, `details`, `mappings` | Saved catalog, file observations, hashes and folder mapping checks |
| `import` | `roms`, `compare`, `metadata`, `review-deletions` | Plan cartridge payload consolidation, bring back missing metadata/media, or review legacy device deletions |
| `export` | `plan`, `sync`, `build`, `refresh`, `transfer` | Select games and distribute them using a device profile |
| `metadata` | `status`, `audit`, `compare`, `consolidate-case`, `consolidate-scummvm`, `map-media`, `enrich`, `cleanup-gamelist`, `refresh`, `import-arcade`, `import-compat`, `arcade-report`, `rename-media`, `normalize-media`, `clean-media` | Inspect, consolidate and maintain metadata and media |
| `device` | `list`, `show`, `add-systems`, `remove-systems`, `sync`, `review` | Inspect/edit profiles and use existing device workflows |
| `scrape` | `fetch`, `fetch-romm` | Look up and fetch missing resources, primarily from ROMM |
| `roms` | `zip`, `dedup`, `clean-zero`, `check-zips`, `playlists`, `curate`, `compare`, `check-dat` | Inspect and maintain ROM payload files |

All inventory actions, parameters and usage are documented in [Inventory](INVENTORY.md).
`metadata status` reads saved catalog observations; `metadata audit` inspects
current local media/XML.

Global options precede the group; action options follow the action:

```bash
./romcurator --roms /mnt/storage/roms --database /tmp/curator.sqlite inventory update --systems gba
```

Use `--device PROFILE` for grouped profile/export/import actions. The existing
`inventory compare PROFILE` and `device review PROFILE` actions retain positional
profiles. Most filters use comma-separated `--systems`; `roms zip`, `roms dedup`
and `metadata arcade-report` use one `--system`. `library refresh` and
`media complete` retain positional system lists. See [the command reference](COMMANDS.md).

## Consolidation workflow

Start with [Inventory: first catalog and later updates](INVENTORY.md#first-catalog-and-later-updates).

Start with [cartridge ROM consolidation](IMPORT.md#cartridge-rom-consolidation) to identify identical payloads, propose additions and recover zero-filled master copies.

For a quick observation, compare a device system folder with the master. This comparison uses filenames
and sizes by default; it does not account for layout routing:

```bash
./romcurator import compare \
  --source /run/media/erol/STORAGE/games-internal/roms/gba \
  --target /mnt/storage/roms/gba --detail
```

For multi-file arcade ZIPs, add `--ext zip --verify-size-mismatches` to hash
members only in same-name archives with different compressed sizes. An optional
new `--report PATH` records details. Same-size and unmatched files remain
unverified. See [ZIP verification](ARCHIVE_MAINTENANCE.md#compare-folders).

To consolidate artwork, videos and manuals by file path, use the equivalent
media-only comparison:

```bash
./romcurator metadata compare --source /media/card/roms/gba --target /mnt/storage/roms/gba --detail
./romcurator metadata compare --source /media/card/roms/gba --target /mnt/storage/roms/gba --execute
```

This compares contents at exact relative paths and copies only absent files.
It needs no profile, inventory or gamelist, and leaves ROMs/XML and existing
target files untouched. Both directories must exist and use the same relative
media layout; no filename or system-alias translation is performed. See
[media comparison](MEDIA.md#compare-and-copy-missing-media). XML generation with
`metadata enrich` remains a separate step after consolidating the files.

When source/card ROMs use different names or raw files instead of NAS ZIPs, use
[`metadata map-media`](MEDIA.md#map-differently-named-media-before-cleanup) before
cleaning orphan candidates:

```bash
./romcurator metadata map-media --system gb --source /media/card/roms/gb --target /mnt/storage/roms/gb --report /tmp/gb-media-map-preview.json
```

This uses singular `--system` and two system directories. It matches uncompressed
cartridge bytes, then proposes NAS-stem copies of media linked through the card
XML or exact card-ROM stems. Add `--execute` and a new report path to create the
copies; original media, ROMs and XML remain unchanged. Unverified or conflicting
media remains for review and must not be blindly recycled.

Import missing metadata/media for verified matching ROMs using the device's
profile and target layout. Start with a preview and inspect its JSON report:

Both sides need existing gamelists. If the master has none, generate its entries
first with `metadata enrich --systems gba --offline --execute`; then preview the
incoming import before asking ROMM to fill remaining gaps.

```bash
./romcurator import metadata --device odroidgosuper --systems gba \
  --source /run/media/erol/STORAGE/games-internal/roms \
  --report /tmp/gba-import-preview.json --verbose

./romcurator import metadata --device odroidgosuper --systems gba \
  --source /run/media/erol/STORAGE/games-internal/roms \
  --report /tmp/gba-import-applied.json --verbose --execute
```

Use a new report filename for every run. This is the existing reconciliation
workflow under a clearer name. It fills missing master values and assets;
conflicting values and personal fields remain for review. It does not copy
unmatched ROMs, overwrite existing values, infer deletions or write to the card.
The hash cache and JSON report may be written during a preview. A device profile
is required; `--source` alone does not supply target layout information.

ROM payload import is available for mapped cartridge systems through [`import roms`](IMPORT.md),
with one system per plan and a 64 MiB payload limit.
Disc/folder-based imports, general overwrite decisions and a complete two-way baseline
remain future work. The current incoming-media workflow expects media accessible
through the source ROM tree and gamelist; separate ES-DE media roots are not
handled by this import action.

After importing useful device metadata, fill remaining gaps and update XML:

```bash
./romcurator metadata enrich --systems gba
./romcurator metadata enrich --systems gba --execute
./romcurator inventory update --systems gba
./romcurator metadata status --systems gba
```

Enrichment preserves existing XML, adds unlisted ROMs, resolves local media and
cached text first, then fetches remaining gaps through ROMM. Add `--offline` to
use local files/cache only. For resource lookup without enrichment:

```bash
./romcurator scrape fetch --systems gba --lookup
```

Plan and export a device selection:

```bash
./romcurator export plan --device odroidgosuper --systems gba
./romcurator export sync --device odroidgosuper --systems gba \
  --dest /run/media/erol/STORAGE/games-internal/roms
./romcurator export sync --device odroidgosuper --systems gba \
  --dest /run/media/erol/STORAGE/games-internal/roms --execute
```

Omit `--systems` to use all systems selected by that profile. `--dest` overrides
the profile destination. The existing ES-DE `--media-dest` and
`--gamelists-dest` options are available for exports. Arbitrary exports without
a device profile are not added by this remapping.

`export sync` runs the full workflow, including inventory refresh and frontend
preparation. `export build`/`refresh` manage the legacy local export and manifest;
`export transfer` transfers an existing selection. These are distinct actions,
not required extra steps after `export sync`.

## Compatibility and write behavior

All original commands remain callable, including `gen-gamelist`, `scrape-media`,
`dedup-roms`, `build`, `rom-rsync` and `device sync PROFILE --reconcile`.
Existing `library refresh` and `media complete` routes also remain supported;
their group names now show help without an action. `--advanced-help` lists the
compatibility commands. See the [complete mapping](FEATURE_MAP.md).

Grouped aliases retain the original tool's arguments and execution behavior.
For example `roms dedup` uses `--system`, whereas `metadata enrich` accepts
comma-separated `--systems`. Grouped profile selection uses `--device PROFILE`;
existing `device sync` and `device review` still accept a positional profile.
Incoming `import metadata` uses `--source` and `--report` in place of legacy
`device sync --reconcile` options `--dest` and `--reconcile-report`. Do not pass
`--reconcile`, `--rehash`, `--no-hash-cache` or `--verbose` to `export sync`.
`export sync` does not accept `--delete`; that opt-in remains on `export transfer`.

Mutating file workflows preview by default and require `--execute`. Inventory
scan/update/verify write the catalog when explicitly invoked. `metadata refresh`
and classification imports write their cache/mapping data without `--execute`;
`device add-systems` and `remove-systems` write profile YAML directly. Actions
that generate report files say so in their help. No execution flags or deletion
confirmation controls have been removed.
