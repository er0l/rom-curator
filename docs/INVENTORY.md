# Inventory and reports

[Documentation index](README.md) · [Project overview](../README.md)

Start with the [master catalog guide](MASTER_CATALOG.md). The grouped commands
build and inspect the durable SQLite catalog:

```bash
./romcurator inventory scan
./romcurator inventory update --systems switch
./romcurator inventory status
./romcurator inventory verify --systems gba
```

The sections below also explain the compatible ROM-file index and the retained
legacy `report` command. The legacy report does not include the new catalog's
media references, XML snapshots or hash history.

Startup and `status` show a compact, read-only inventory report (totals and largest
systems) without generating a report file. The detailed `report` command below
adds extensions, regions, duplicate candidates and other breakdowns.

- [Inventory](#inventory)
- [Incremental Rescans](#incremental-rescans)
- [Filename Parsing](#filename-parsing)
- [Reports](#reports)
- [Database and performance](#database-and-performance)

## Inventory

Show the saved master catalog without scanning:

```bash
python3 romcurator.py inventory status
```

Bare `inventory` shows usage help. Use `inventory status --help` (or any other
action followed by `--help`) to see the supported parameters.

Build the catalog with `inventory scan`. For later refreshes, scope the update
to one or more system folders without walking the entire archive:

```bash
python3 romcurator.py inventory update --systems switch
python3 romcurator.py inventory update --systems gba,nes,snes
```

When `--systems` is used, stale-row removal is also scoped to those folders
so the rest of the database is never touched.

The scanner captures:

- system from the top-level folder
- filename
- extension
- absolute path
- relative path
- size
- modified time
- parsed title
- region
- revision
- beta/prototype/translation/hack flags

The scanner is designed for large libraries:

- uses streaming `os.walk`
- does not build a giant file list in memory
- avoids hashing large ROM files
- uses `size:mtime` scan keys
- commits SQLite writes in batches

## Incremental Rescans

The inventory database tracks every file in a `scan_state` table:

```sql
scan_state(path, scan_key, last_seen)
```

On later scans, unchanged files are skipped while their `last_seen` timestamp is
updated. If a file disappears from disk, stale rows are removed from both
`roms` and `scan_state` after the scan completes.

## Filename Parsing

The parser handles common ROM naming tags such as:

```text
Chrono Trigger (USA) (Rev 1).sfc
```

It extracts useful metadata such as:

- title: `Chrono Trigger`
- region: `USA`
- revision: `Rev 1`
- beta/prototype/demo/translation/hack flags

## Reports

Generate inventory reports:

```bash
python3 romcurator.py report
```

Scope a report to one or more systems:

```bash
python3 romcurator.py report --systems switch
python3 romcurator.py report --systems switch,ps3
```

Reports include:

- total files / games
- total size
- systems by size (shows game count for folder-based systems, file count otherwise)
- extension breakdown
- largest ROMs
- region breakdown
- possible duplicates

Scoped reports have no row-count limit, drop the redundant Systems by Size
table when only one system is requested, and are saved with the system
name(s) in the filename.

## Database and performance

Inventory uses SQLite, batched writes and indexes for common lookups. The database
also holds optional ROMM, arcade and scraper caches; it is more than a list of ROMs.
Inventory does not hash ROM contents. An unchanged size and modification time let
later scans skip filename parsing and row replacement.

NAS access from a laptop can add latency to directory walks, media checks and
SQLite operations. Running on the NAS avoids many network round trips. A local
database is another option: set `paths.database` in your private configuration,
then run inventory and any metadata imports again to populate it. Keep a local
database separate for each machine.

Continue with [system mappings](SYSTEMS.md), [ROMM metadata](ROMM_SYNC.md), or
[profile selection](PROFILES.md).
