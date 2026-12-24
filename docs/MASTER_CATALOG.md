# Master library catalog

[Documentation index](README.md) · [Inventory and legacy reports](INVENTORY.md)

The master catalog is stored in the configured `paths.database` SQLite database.
For the home NAS this is `/mnt/storage/roms/.curator/inventory.sqlite`. The master
can be any configured folder; it does not have to be a NAS. Media and ROM bytes
stay in their existing folders. No library reorganization is needed to build it.

## Commands

```bash
./romcurator inventory check
./romcurator inventory systems
./romcurator inventory scan
./romcurator inventory status
```

`scan` rebuilds observations, including existing gamelists and media references.
It preserves ROMM/MAME data, catalog identity, previous XML observations, field
candidates and scan history. It never changes ROMs, media or gamelists.

For ordinary refreshes, or a selected system:

```bash
./romcurator inventory update
./romcurator inventory update --systems switch
./romcurator inventory scan --systems gba,snes
./romcurator inventory status --systems snes --json /tmp/snes-catalog.json
./romcurator inventory compare odroidgosuper
```

`update` still enumerates and stats files. It reuses unchanged XML observations
and file hashes; directory timestamps alone cannot prove a subtree unchanged.
`scan` rereads XML, but neither command reads ROM payloads to hash them. Add
`--verbose` to either to see each observed file.

These inventory actions intentionally write SQLite without `--execute`: they
observe the library and update its index. `status`, `report`, `systems`, `compare` and
`check` are read-only unless a report output is explicitly requested. JSON output
must be a new file. Existing commands such as `report`, `scan-systems`,
`compare-systems` and `mappings` remain available.
Bare `inventory` shows usage help and examples without loading the library.
Use `inventory status` to view saved observations, or explicit `inventory scan`
and `inventory update` to build or refresh them. `inventory report` remains an
alias for `inventory status`. If no catalog exists, status tells you to run
`inventory scan`.

Every action has its own help with supported parameters:

```bash
./romcurator inventory
./romcurator inventory status --help
./romcurator inventory scan --help
./romcurator inventory update --help
./romcurator inventory verify --help
```

`inventory status` displays tables with game and file counts, readable sizes,
images, videos and manuals for each system. A second table summarizes missing
entries, text metadata, current verified hashes and XML media references.
Issue counts use **each selected system's latest observation**, even when a more
recent scan covered other systems. Library-wide issues from the latest scan or
update are shown separately only when no system filter is supplied. These are
saved scan/update observations; reporting does not recheck files or run hashing.
The JSON report retains integer byte counts and includes `system_totals` for
further analysis. Unavailable systems with no saved files are summarized rather
than listed individually.

MAME metadata import now also has a functional command:

```bash
./romcurator metadata import-arcade --xml /path/to/mame.xml
```

This classifies games; it does not import ROM files. The original `arcade-import`
command remains an alias with the same options.

## What SQLite contains

| Tables | Contents |
| --- | --- |
| `catalog_meta` | Schema version, stable library ID and configured master root |
| `catalog_systems` | Canonical system, mapped folder, folder-based setting, availability and latest observation run |
| `catalog_files` | Master-relative path, category, size, nanosecond timestamps, filesystem/file identity, presence, last observation and current hash evidence |
| `catalog_games` | Game entries from XML and disk, parsed filename tags, presence, file/directory type and bundle identity status |
| `catalog_game_files` | Current relationship between game entries and their payload components |
| `catalog_xml` | Gamelist source path, content hash and sanitized XML snapshots preserving custom fields and duplicate candidates |
| `catalog_metadata` | Text-field candidates, validation status, XML provenance and current/superseded observations |
| `catalog_media` | Game/field media references, asset paths and linked/missing/invalid status |
| `catalog_runs` | Scan/update/verification scope, timestamps, completion state and counters |
| `catalog_issues` | Duplicate XML paths, unresolved bundles, missing payloads, unmapped folders and inspection failures |
| `catalog_hashes` | Successful SHA-256 verification history and the file fingerprints it describes |

Existing `roms`/`scan_state` tables remain usable by existing exports and reports.
The catalog refreshes their ROM-file observations for successfully scanned
systems, while preserving cached ROMM data and MAME classifications.

Counts distinguish **game entries**, **payload files**, **media files** and
**bytes**. Entries are not deduplicated logical titles: regions, revisions,
alternate launchers and explicit XML entries can still represent variants.
Unlisted filesystem ROMs are included. CUE/GDI/M3U/CCD dependencies are grouped
using the conservative descriptor reader. A complete directory game includes its
observed nested payload files, including engine images/audio excluded by the
legacy index. Unknown launcher dependencies are recorded for review.

XML candidates are observed without automatically selecting or merging conflicts.
Duplicate values remain in the sanitized source snapshot; the field table holds
a candidate per field/source snapshot. Future import planning can review them.
The catalog does not rewrite XML to resolve duplicates or invalid dates.

BIOS/firmware, save directories, common save-file extensions, favorites, play
counts and last-played fields are outside this first scope. Personal fields are
removed before XML snapshots are stored. Hidden application folders and backups
are not scanned. This is a game library catalog, not a device backup.

Media referenced by XML is checked with the existing small signature validator.
The report also counts media files without an observed XML reference. This is
**not proof of orphaned media** and does not authorize removal. Unlinked asset
association, replacement quality decisions and complete cross-source provenance
will be handled by the later import planner.

## Hashes and game manifests

```bash
./romcurator inventory verify --systems gba
./romcurator inventory verify --systems gba --rehash
```

Verification reads observed ROM payload files using streamed SHA-256. Unchanged
verified files are reused unless `--rehash` is supplied. A game manifest is only
available when all its known components have current hashes and its dependency
identity is resolved. A changed file requires `inventory update` before hashing.

These are **stored-file hashes**. They do not equate differently compressed ZIPs
or different image formats and do not validate archive integrity. The existing
GBA payload cache is separate because it hashes normalized uncompressed content.
Hashes are not a historical device-sync baseline. Scanning the multi-terabyte
master does not automatically start a full payload verification pass.

## Failure handling and NAS operation

Each system's filesystem observation is inspected and published as a unit. A
failed walk or concurrently changed observed file rolls that system back and
keeps its previous observations. Completed systems are retained. Malformed or
unreadable XML is reported separately: valid filesystem ROMs are still indexed,
while metadata from that XML is not imported. The system is marked
`metadata_error` and the run partial. Earlier metadata candidates remain in
history. Symlinks and unsafe XML references are recorded as issues and never
followed; they do not hide the remaining valid files. A missing
system folder is marked unavailable rather than causing mass missing-file
inference; a missing master root stops before scanning. Successful observations
mark absent files missing in the catalog rather than deleting their history.
Unmapped visible root folders are reported for review and are not silently
claimed as scanned systems. They make the run partial until mapped or excluded.

Catalog writers use a local lock in the database directory. Run catalog updates
on the NAS itself for speed and avoid concurrent legacy database writers. Back
up SQLite using its backup API so committed WAL content is included; copying only
the main `.sqlite` file while it is live is insufficient. Keep catalog backups
with the library: source history and decisions are not replaceable by a file scan.

This first delivery builds master observations. Device source registration,
new-ROM import plans, reviewed overwrites and acknowledged distribution baselines
are subsequent work; scanning does not create them.
