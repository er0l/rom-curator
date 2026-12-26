# Inventory

[Documentation index](README.md) · [Functional commands](CLI.md) · [NAS folder layout](NAS_LAYOUT.md)

This is the complete guide to `inventory`: building the master catalog,
viewing reports, verifying hashes, discovering systems and checking mappings.
The master can be any configured folder; it does not have to be a NAS.
Inventory observes the library. It never changes ROMs, media or gamelists.

- [Choose a command](#choose-a-command)
- [First catalog and later updates](#first-catalog-and-later-updates)
- [Status and reports](#status-and-reports)
- [Verify hashes](#verify-hashes)
- [Check folder mappings](#check-folder-mappings)
- [Discover systems and compare a profile](#discover-systems-and-compare-a-profile)
- [Mapping model](#mapping-model)
- [What SQLite contains](#what-sqlite-contains)
- [Failures and NAS operation](#failures-and-nas-operation)

## Choose a command

Run from the repository with the virtual environment active:

```bash
./romcurator inventory
./romcurator inventory status --help
./romcurator inventory scan --help
```

Bare `inventory` shows help without loading configuration or accessing the library.
Every action supports `--help` and lists its own parameters.

| Command | Parameters beyond `--help` | Purpose and writes |
| --- | --- | --- |
| `inventory status` | `--systems SYSTEM,...`, `--json NEW_PATH` | Read saved catalog tables; JSON is written only when requested |
| `inventory report` | Same as `status` | Compatibility alias for `status` |
| `inventory scan` | `--systems SYSTEM,...`, `--verbose` | Rebuild file/XML/media observations in SQLite; preserve history and caches |
| `inventory update` | `--systems SYSTEM,...`, `--verbose` | Refresh observations in SQLite; reuse unchanged XML/media validation and hashes |
| `inventory verify` | `--systems SYSTEM,...`, `--rehash` | Read ROM payload files and store SHA-256 evidence/manifests in SQLite |
| `inventory check` | `--target TARGET`, `--require-present` | Read-only folder-boundary and mapping validation; no catalog required |
| `inventory systems` | None | Read-only discovery of present, absent and unknown system folders |
| `inventory compare PROFILE` | Positional profile name | Read-only comparison of discovered folders with a profile's included systems |
| `inventory mappings` | `--check-nas`, `--target TARGET`, `--require-present` | Print mapping definitions, or perform a NAS check with `--check-nas` |
| `inventory details` | `--systems SYSTEM,...`, `--reports DIR` | Print the legacy detailed ROM breakdown and save a timestamped report |

Use **canonical system keys** from `mappings/systems.yaml` in `--systems`, not
necessarily disk folder names. For example canonical `msx` maps to NAS `msx1`.
Omitting `--systems` covers all configured game systems for catalog operations.
Folder discovery and layout checks cover the configured root, not a system subset.

Global path overrides go before `inventory`:

```bash
./romcurator --roms /mnt/storage/roms \
  --database /mnt/storage/roms/.curator/inventory.sqlite inventory scan
```

`scan`, `update` and `verify` intentionally write catalog metadata without an
`--execute` flag. They do not modify library files or contact ROMM. Use
[metadata and scraping workflows](CLI.md) to enrich gamelists or fetch media.

## First catalog and later updates

```bash
./romcurator inventory check
./romcurator inventory scan
./romcurator inventory status
```

For normal refreshes or a selected system:

```bash
./romcurator inventory update
./romcurator inventory update --systems gba
./romcurator inventory scan --systems gba,snes --verbose
```

Both scan and update walk directories and inspect file attributes. Update is
incremental, but still checks disk contents: directory timestamps alone cannot
prove a subtree unchanged. Scan rereads XML; update reuses unchanged XML
observations and media validation. Neither reads ROM payloads for hashing.
`--verbose` prints each observed file.

The catalog includes unlisted ROMs found on disk, XML game entries, media files
and references. CUE/GDI/M3U/CCD dependencies are grouped conservatively;
directory games include their observed payload components. Unknown dependencies
are recorded for review. A parent system scan skips separately mapped children.

Refreshes are scoped to selected systems. Successful observations mark files
that disappeared as missing; catalog history is retained. The compatible legacy
ROM-file index is refreshed too. Scanning preserves ROMM/MAME caches, catalog
identity, previous source snapshots and device decisions.

## Status and reports

```bash
./romcurator inventory status
./romcurator inventory status --systems snes
./romcurator inventory status --systems gba,snes --json /tmp/catalog-report.json
```

Status reads saved SQLite observations without scanning files, hashing ROMs or
contacting providers. If no catalog exists, run `inventory scan` first.
The JSON destination must be a new file; existing files are refused.

The system table shows present game entries, files, readable size, images,
videos, manuals and observation status. The metadata/checks table shows missing
entries/files, current text fields, verified hashes and XML media references.
Unavailable systems without saved files are summarized rather than listed.

| Count | Interpretation |
| --- | --- |
| Game entries present | Observed game paths, not deduplicated titles; variants and alternate launchers can count separately |
| Files | All present catalog files, including ROM components, media and XML; a multi-file game contributes multiple files |
| Missing game entries | Recorded game paths with no observed payload; often stale XML references |
| Missing previously observed files | File observations now missing after a successful refresh; history is retained |
| Current text metadata fields | Observed field candidates, not a count of completely described games |
| XML references: linked / missing / invalid | References checked against an available valid asset, absent asset or unsafe/invalid resource |
| Media without XML references | Files with no observed current reference; this is **not proof of orphaned media** |
| Current SHA-256 verification | Hashes still matching their observed file fingerprints; zero means not verified |

Issues come from each selected system's latest observation, even if a later run
covered another system. Library-wide issues from the latest scan/update are
shown separately only in unfiltered reports. These are saved observations;
unavailable or failed systems can retain older file/metadata counts.
JSON retains numeric byte counts, per-system totals and source run information.

For the legacy ROM-file report:

```bash
./romcurator inventory details --systems switch,ps3
./romcurator inventory details --systems snes --reports /tmp/curator-reports
```

This uses the compatible `roms` index and includes extensions, regions, largest
ROMs, filename-based duplicate candidates and system sizes. It prints results
and saves a timestamped file; it does not include all catalog XML/media/hash
history. Scoped reports have no row limit and include system names in filenames.
The original top-level `report` remains an alias for this tool, not for catalog
status. Startup and top-level `status` show overall readiness and a compact
legacy inventory overview; they are separate from catalog status.

## Verify hashes

```bash
./romcurator inventory verify --systems gba
./romcurator inventory verify --systems gba --rehash
```

Verification streams observed ROM payload files through SHA-256 and stores the
result. Current hashes are reused unless `--rehash` is supplied. If a file has
changed since observation, run `inventory update` before verifying it again.
A game manifest is complete only when all known components have current hashes
and dependency identity is resolved.

These are stored-file hashes: differently compressed ZIPs can have different
hashes even when uncompressed game content is the same. Verification does not
validate archive decompression or create a historical device-sync baseline.
The normalized GBA reconciliation payload cache is separate. Start with a system
subset; hashing the entire multi-terabyte library is an explicit, lengthy task.

## Check folder mappings

```bash
./romcurator inventory check
./romcurator inventory check --target unofficialos
./romcurator inventory check --target emudeck
```

Check answers: **Can ROM Curator account for this master's system folders, and
where would those systems be routed for the chosen target?** It is read-only,
needs no SQLite catalog and contacts no providers.

It loads `mappings/systems.yaml` and configured layout definitions, validates
their structure/references, then checks physical system-folder boundaries.
The target defaults to Batocera when its configured layout is available.
`--target` selects another configured layout; it does not change the master or
select a device profile. Target names are layout keys such as `batocera`,
`unofficialos` and `emudeck`, not profile names such as `odroidgosuper`.

The check inspects root directories, explicitly mapped nested paths and namespace
containers. It does not walk game/media contents or classify every subfolder
inside a mapped system as a separate system. It detects unmapped folders, case
mismatches, duplicate/case-conflicting mapping paths, blocked non-directory
paths, mapped-but-ignored paths and symlinks. Symlinks are not followed: supply
the physical root and physical system directories.

### Reading the output

| Output | Meaning | Required action |
| --- | --- | --- |
| `Mapped folders present` | Configured system paths found, including nested paths and support entries | None |
| `unavailable` | Mapping definitions for folders not found in this collection | None unless you expected those folders to exist |
| `ignored` | Hidden or explicitly excluded entries encountered at checked directory boundaries | None if these are intentional support/application folders |
| `OK` | A mapped folder exists and its configured destination name matches | None; this does not certify ROM quality or compatibility |
| `ROUTE arcade -> mame` | Export translates the NAS folder to another target name | Keep the NAS folder as it is; export handles routing |
| `NO TARGET MAPPING` | The selected layout has no verified destination for this system | Keep it on the master; add a reviewed layout route only if you intend to export it there |
| `SUPPORT bios` | Recognized support data, outside game-system export | Deploy BIOS separately when needed |
| `SHARED` | Multiple source systems route to the same destination | No automatic fix; export sync refuses conflicting ROM/media paths |
| `error: ...` | A structural or filesystem problem was found | Review the specific problem before proceeding |
| `NAS mapping validation: OK` | No mapping-check warnings or errors were found | No corrective action required |

For the example with **67 present, 66 unavailable and 4 ignored**, nothing needs
fixing when the final line is `NAS mapping validation: OK`. The absent systems
are optional; do not create 66 empty folders. The five routes are the two arcade
sources to `mame` and three CPS sources to `fbneo`. `ags`, `android` and `switch`
have no verified route in that configured Batocera layout; they stay on the NAS
and are skipped for that target. This is not proof that a frontend or emulator
cannot support them. BIOS is counted separately as support data.
An explicit `export sync --systems` request for a system without a verified
target route fails rather than guessing a destination.

For Odroid export naming, use `--target unofficialos`. To inspect what its
profile selects, use `export plan --device odroidgosuper`.
No NAS renaming or target mapping edits are needed just to pass this check.

### Handling actual errors

For an unmapped game folder, review/add a canonical entry with its exact NAS
path in `mappings/systems.yaml`. Add target routes only where verified and
needed. If it is support data, exclude it instead of inventing a game system.
Private exclusions can be configured in `config.local.yaml`:

```yaml
scan:
  ignore_hidden: true
  exclude_system_folders: [.curator, .exports, downloads]
```

Use exclusions only for intentional non-library folders. For case mismatches,
blocked paths, ignored mappings or symlinks, correct the reported configuration
or physical path explicitly. An inaccessible/missing root or zero recognized
systems fails the check; inspect the mount before changing mappings. This check
cannot prove that a partially populated root is the intended mount.

Missing mapped systems only become errors with the optional strict flag:

```bash
./romcurator inventory check --require-present
```

This requires the whole mapping catalog to exist and is normally inappropriate
for a personal collection. Errors return exit status 1; warnings alone do not.
Missing target routes and naming differences do not fail NAS validation.

Check does **not** verify ROM payload identity, archive integrity, gamelist/XML
validity, media completeness, BIOS contents, emulator support or profile fitness.
Use `inventory verify` for stored hashes, `metadata audit` for local media/XML
references, and `export plan` for profile selection. Layout paths and device
compatibility are separate concerns.

## Discover systems and compare a profile

```bash
./romcurator inventory systems
./romcurator inventory compare odroidgosuper
```

`systems` lists mapped folders that are present, mapped folders that are absent
and unknown visible root folders. Discovery applies hidden-folder/exclusion
settings and resolves explicit NAS subpaths. It is a quick discovery view;
use `check` for stricter structural, case and symlink validation.

`compare PROFILE` compares discovered folders with the profile's
`include_systems` list. It reports included systems, present systems not included,
and included systems whose folders are missing. It does not compare card ROMs,
test emulator compatibility or calculate the final game selection. Its legacy
suggestions still use `profile-add`/`profile-remove`; the functional equivalents
are `device add-systems` and `device remove-systems`. Review profile changes with
the [device profile guide](PROFILES.md).

## Mapping model

Canonical keys, master folders and target folders are separate:

```yaml
# mappings/systems.yaml
msx:
  nas: msx1
```

Commands use `--systems msx`, while the checker prints physical folder `msx1`.
Target aliases live in `mappings/layouts/*.yaml`; the first alias is the export
destination. Routes translate export paths without renaming sources. See
[NAS layout](NAS_LAYOUT.md) for the physical folder tree, media locations and
complete configured system catalog.

Inspect definitions without inspecting the filesystem:

```bash
./romcurator inventory mappings
```

`inventory mappings --check-nas` is equivalent to `inventory check`; `--target`
and `--require-present` require `--check-nas` on the mappings action. The shorter
`check` action already selects that mode.

NAS paths can include explicitly mapped children; parent scanning skips their
files to avoid duplicate ownership. The current `mame2003-plus` mapping uses its
own top-level folder alongside `arcade`, preserving the two ROMset collections.
Batocera routes both to shared `mame`; UnofficialOS routes them to shared
`arcade`. Profiles should select the intended collection. Selected entries merge
into one output gamelist; conflicting ROM/media destination paths stop sync.
Hidden `.arcade/` runtime archives are excluded from catalog scanning. A folder
move does not rewrite gamelist paths or migrate shared media; the scan reports
the observations and preserves old catalog history.

| Setting | Purpose |
| --- | --- |
| `folder_based: true` | Treat game directories as units with multiple payload components; legacy exports include their files together |
| `subfolder_exclude: true` | Exclude untagged subfolder data from legacy region/duplicate analysis |
| `extensions: [gba, agb, mb]` | Declare extensions used by `roms check-zips` to flag misplaced archive members |

Use the definitions in `systems.yaml` rather than assuming every directory is a
game or every file is standalone. Filename parsing captures title, region,
revision and beta/prototype/demo/translation/hack tags, for example
`Chrono Trigger (USA) (Rev 1).sfc`.

## What SQLite contains

The catalog uses configured `paths.database`, currently
`/mnt/storage/roms/.curator/inventory.sqlite` on the home NAS. ROM/media bytes stay
in their folders; no library reorganization is required.

| Tables | Stored observations |
| --- | --- |
| `catalog_meta` | Schema version, stable library ID and configured master root |
| `catalog_systems` | Canonical key, NAS path, folder-based setting, availability and latest run |
| `catalog_files` | Relative path, category, size, nanosecond timestamps, filesystem identity, fingerprint, presence/history and hash evidence |
| `catalog_games` | Game paths from XML/disk, filename tags, presence and bundle identity status |
| `catalog_game_files` | Relationship between games and payload components |
| `catalog_xml` | Source paths/hashes and sanitized XML snapshots, including custom fields and duplicate candidates |
| `catalog_metadata` | Text-field candidates, validation, provenance and current/superseded observations |
| `catalog_media` | Game/field references, asset paths and linked/missing/invalid status |
| `catalog_runs`, `catalog_issues` | Scope, timestamps, completion state, counters and inspection problems |
| `catalog_hashes` | Successful SHA-256 verification history and associated fingerprints |

Existing `roms` and `scan_state` tables remain for legacy tools and exports;
their ROM observations are refreshed for successfully scanned systems. ROMM,
arcade and scraper caches can coexist in the database.

BIOS/firmware, save directories, common save extensions, favorites, play counts
and last-played fields are outside catalog scope. Personal fields are removed
before XML snapshots are stored. Hidden application directories and backups are
excluded. Duplicate/conflicting XML values remain for review; scanning does not
merge them, rewrite dates or select a winner. Source history is not a complete
device-sync baseline or a new-ROM import plan.

## Failures and NAS operation

A failed walk or file that changes during observation rolls that system back,
retaining previous observations; completed systems remain committed. Unreadable
XML does not hide valid filesystem ROMs: files are indexed, metadata from that
XML is excluded, the system becomes `metadata_error` and the run is partial.
Earlier metadata candidates remain in history. Unsafe XML references and
symlinks are recorded as issues and not followed.

A missing system is marked unavailable instead of inferring mass deletion.
A missing master root stops the operation. A full-root observation reports
unmapped visible folders and remains partial until reviewed/mapped or excluded.
Partial/error scan or update runs return exit status 1.

The legacy inventory refresh used by enrichment and export also refuses
unreadable files/directories and a changed scan root. Its SQLite updates and
stale-record pruning are committed only after the whole selected scope has
been read successfully. A failed scoped system retains its previous rows;
earlier completed systems remain committed. A full-library legacy refresh is
one scope and rolls back together. Ignored symlinks remain excluded.

Run on the NAS for faster directory walks and SQLite access. A local database
can reduce network latency, but use a separate catalog for each master/machine
and rebuild/import the needed observations there. Catalog writers use a lock
beside SQLite; avoid concurrent legacy database writers. When a root-run NAS
operation creates a lock beside an existing user-owned database, it inherits the
database owner/group and group permissions. A permission-denied error on
`inventory.sqlite.catalog.lock` usually means an older root-owned private lock.
Have the NAS administrator match that lock's owner/group to the database and grant
owner/group write access while holding the lock. Do not delete or recreate an
active lock: other writers may still hold its inode.

Back up live SQLite through its backup API so committed WAL content is included.
Copying just the `.sqlite` file while it is live is insufficient. Keep backups:
source snapshots and history cannot be reconstructed by a fresh scan alone.
