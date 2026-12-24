# Archive maintenance and playlists

[Documentation index](README.md) · [Project overview](../README.md)

Compress ROMs, inspect archives, deduplicate titles and prepare multi-disc playlists. Run mutations against a small disposable sample first.

- [zip-roms](#zip-roms)
- [dedup-roms](#dedup-roms)
- [zip-check](#zip-check)
- [Recycle bin](#recycle-bin)
- [gen-m3u](#gen-m3u)
- [Compare folders](#compare-folders)
- [Move a collection](#move-a-collection-out-of-another-system)

## zip-roms

Compress uncompressed single-file ROMs (.nes, .sfc, .gba, etc.) into individual .zip archives in place. The original is moved to the recycle bin after the zip is verified.

```bash
python3 romcurator.py zip-roms               # dry-run all systems
python3 romcurator.py zip-roms --system gba  # dry-run one system
python3 romcurator.py zip-roms --execute     # actually zip
```

CD-ROM formats (.bin/.cue, .iso, .img) are intentionally skipped — they involve companion files and need manual handling. After execution, refresh the catalog as described in [Inventory](INVENTORY.md#first-catalog-and-later-updates).

## dedup-roms

Identify duplicate ROMs (same title, multiple regions or variants) using inventory database metadata, and move the lower-priority copies to the recycle bin.

```bash
python3 romcurator.py dedup-roms                             # dry-run all systems
python3 romcurator.py dedup-roms --system snes               # dry-run one system
python3 romcurator.py dedup-roms --preferred-regions USA Europe Japan --execute
```

Priority ordering (highest wins):

1. Region — matches `--preferred-regions` order
2. Not-beta > beta
3. Not-proto > proto
4. Not-hack > hack
5. Compressed format (.zip > .7z > .chd > .cso > .pbp > .iso > .bin > .img > raw)
6. Filename alphabetical

Files that are never considered duplicates:

- `.cue`, `.gdi`, `.sub`, `.sbi`, `.m3u` — companion/cuesheet files that must travel with their primary disc image
- Files inside game subfolders of `folder_based` systems (e.g. ScummVM data files, megacd audio tracks, switch update packages)

After execution, refresh observations using the [Inventory guide](INVENTORY.md#first-catalog-and-later-updates).

### ROMM cross-title duplicates (`--romm-dupes`)

Some games were released under completely different titles in different markets.
No-Intro encodes these as separate titles, so the standard title-based dedup
misses them.  ROMM links them via a shared `igdb_id`.

```bash
python3 romcurator.py dedup-roms --system snes --romm-dupes           # report only
python3 romcurator.py dedup-roms --system snes --romm-dupes --execute # also move losers
```

Example — both files are the same game:
```
KEEP  90 Minutes - European Prime Goal (Europe).zip  — ROMM: '90 Minutes European Prime Goal'
MOVE  J.League Soccer Prime Goal 3 (Japan).zip       (ROMM: region Europe beats Japan)
```

The same priority rules apply (region → format → filename).  Groups that
contain any hack / beta / prototype ROM are automatically skipped — ROMM
sometimes maps ROM hacks under the same IGDB id as the original, which would
incorrectly flag them as duplicates.

Requires `romm-sync` to have been run so the `igdb_id` field is populated.

## zip-check

Verify that ZIP archives contain files matching the expected system extensions.
Useful after bulk-importing ROMs to catch misplaced files (e.g. `.gbc` ROMs
zipped into the `gb/` folder).

```bash
python3 romcurator.py zip-check                        # check all systems with extension rules
python3 romcurator.py zip-check --systems gb,gbc,gba   # check specific systems
python3 romcurator.py zip-check --verbose              # also show OK systems
```

For each ZIP file in a system folder, the tool opens the archive and checks
every inner file's extension. It flags only **clear mismatches** — extensions
that unambiguously identify a different system. Generic extensions (`.bin`,
`.iso`) that appear in many systems are ignored to avoid false positives.

Example output:

```
gb — 2 ZIP(s) with wrong-system content:
  gb/Link's Awakening DX (USA).zip  [.gbc → gbc]
  gb/Metroid II (USA).zip           [.gbc → gbc]

Checked 3 systems, 847 ZIP files.
2 ZIP(s) contain wrong-system files.
```

Extension rules are configured per system in `mappings/systems.yaml` via the
`extensions:` key. Systems without an `extensions` list are skipped.
Currently configured: `gb`, `gbc`, `gba`, `nes`, `famicom`, `fds`, `snes`,
`n64`, `nds`, `gamegear`, `mastersystem`, `megadrive`, `sega32x`, `lynx`,
`ngp`, `ngpc`, `wonderswan`, `wonderswancolor`, `virtualboy`, `pcengine`,
`pokemini`, `atari2600`, `atari5200`, `atari7800`, `sgb`, `supervision`.

## Recycle bin

All archive maintenance tools move files to the recycle bin under their
original relative path:

```
<recycle_bin>/roms/<system>/<filename>
```

The recycle bin path is configured under `paths.recycle_bin` in `config.yaml` (default: `/mnt/storage/recycle_bin`).

## gen-m3u

Generate `.m3u` playlist files for multi-disc games. The tool reads the
inventory database for ROMs that have a disc tag (`Disc 1`, `Side A`, `Tape 2`,
…) and writes one `.m3u` per game into the system's root folder.

```bash
python3 romcurator.py gen-m3u                          # dry-run all systems
python3 romcurator.py gen-m3u --systems psx,ps2        # dry-run specific systems
python3 romcurator.py gen-m3u --execute                # write .m3u files
```

Each `.m3u` lists disc filenames in disc-number order. Existing files are
compared against the expected content and shown as `CREATE`, `UPDATE`, or
`UNCHANGED` — only files that actually need changing are written.

Folder-based systems (switch, scummvm, etc.) are skipped; `.m3u` is relevant
for flat disc-image systems (PSX, PS2, Saturn, Dreamcast with CHDs, etc.).

Disc naming patterns recognised by the parser:

| Pattern | Examples |
|---------|---------|
| Standard No-Intro | `(Disc 1)`, `(Disk 2)`, `(Side A)`, `(Tape 1)`, `(Part 2)` |
| Region before disc | `(NA - Disc 1)`, `(EU - Disc 2)` |
| Disc before region | `(Disc 1 - EU)`, `(Disc 2 - English Patch)` |
| Amiga / C64 / MSX style | `Disk 1`, `Disk A`, `Disk1`, `DiskA`, `Disk 0` |


## Compare folders

This is a filename/size observation, not payload verification. ZIP sizes may differ
for identical ROMs. Matching sizes do not establish that a file is safe to delete.
Use [GBA payload consolidation](IMPORT.md) for verified ROM identity and import plans.

Compare a source folder against a target folder to identify which files are already present before consolidating or deleting. **Read-only — no database changes, no files moved.**

```bash
./romcurator roms compare --source /mnt/storage/roms/cps1 --target /mnt/storage/roms/arcade
```

Each file in the source is categorised:

| Category | Meaning |
|----------|---------|
| ✓ Same name + size | Same filename and size; contents have not been verified |
| ⚠ Same name, different size | Same filename but different size; investigate before consolidating |
| ✗ Not in target | Only in source — would be lost if source folder is deleted |

Size mismatches are always printed. Add `--detail` to also list same-size and missing files:

```bash
./romcurator roms compare --source /mnt/storage/roms/cps1 --target /mnt/storage/roms/arcade --detail
```

Filter by extension (default: all common ROM extensions):

```bash
./romcurator roms compare --source /mnt/storage/roms/cps1 --target /mnt/storage/roms/arcade --ext zip,7z
```

Typical use: before consolidating separate sub-system folders (`cps1/`, `cps2/`, `neogeo/`) into a single `arcade/` folder, run `folder-check` on each to confirm all files are already present and flag any version mismatches.


The original `folder-check SOURCE TARGET` command remains supported.


## Move a collection out of another system

After moving `arcade/mame2003-plus/` ROMs to top-level `mame2003-plus/`,
use this script from the repository checkout to migrate their XML entries and
referenced media. Run it on the NAS for local disk performance. Stop frontend
scraping or other XML writers during the migration.

Preview (no ROM, XML or media changes; the requested JSON report is written):

```bash
python3 -m tools.migrate_gamelist \
  --source /mnt/storage/roms/arcade \
  --destination /mnt/storage/roms/mame2003-plus \
  --prefix mame2003-plus \
  --report /tmp/mame2003-plus-migration-preview.json
```

Inspect `blocked`, `missing_media`, `duplicate_paths`, and `copies` in the report.
Use a new report filename for each run. Apply after reviewing:

```bash
python3 -m tools.migrate_gamelist \
  --source /mnt/storage/roms/arcade \
  --destination /mnt/storage/roms/mame2003-plus \
  --prefix mame2003-plus --execute --verbose
```

The script copies referenced assets with SHA-256 verification, preserving their
relative folder names, then writes and verifies the destination gamelist before
removing successfully migrated entries from the source. It keeps all game fields,
attributes, custom XML and duplicate entries. It does not move ROMs, remove original
media, or merge conflicting metadata. Each replaced XML is backed up in its
system's `.curator-backups/`. Execution also saves a JSON plan/result in the
destination's `.curator-backups/`; an interrupted run leaves the initial plan there.

Missing media remains a rewritten reference and is reported for later repair;
this includes artwork previously deleted from `arcade/flyer/`. Missing ROMs,
unsafe paths, different destination media, and differing existing destination XML
entries block that game and leave its source entry in place. Other valid entries
can migrate; exit status 1 means some entries remain blocked. Duplicate entries
remain duplicates for a separate `metadata cleanup-gamelist` review.

A retry recognizes already published identical entries, so an interruption between
the two XML writes does not duplicate them. A failed media copy can leave a partial
destination asset; inspect that reported collision before retrying. No rollback
or media deletion is automatic. Keep the backups until the result is checked.

Finally update only the affected catalog observations:

```bash
./romcurator inventory update --systems arcade,mame2003-plus
./romcurator inventory report --systems arcade,mame2003-plus
```
