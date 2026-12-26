# Archive maintenance and playlists

[Documentation index](README.md) · [Project overview](../README.md)

Compress ROMs, inspect archives, deduplicate titles and prepare multi-disc playlists. Run mutations against a small disposable sample first.

- [roms zip](#roms-zip)
- [roms dedup](#roms-dedup)
- [roms clean-zero](#roms-clean-zero)
- [roms check-zips](#roms-check-zips)
- [Recycle bin](#recycle-bin)
- [roms playlists](#roms-playlists)
- [Compare folders](#compare-folders)
- [Move a collection](#move-a-collection-out-of-another-system)

## roms clean-zero

Find and recycle ROMs whose entire decompressed payload is zero-filled. This
currently supports **GBA only**, with nonempty `.gba` files or single-file ZIPs
containing one `.gba` payload, bounded to 64 MiB. A valid ZIP container can still
contain an unusable all-zero ROM; filename and compressed size do not establish
payload validity. Other corrupt, empty, unsupported or nonzero ROMs are left alone.

```bash
./romcurator roms clean-zero --systems gba
./romcurator roms clean-zero --systems gba --execute
```

The command uses the configured ROM root and recycle bin. To use another library,
put the global `--roms` and `--recycle-bin` options before `roms clean-zero`.
Without `--from-report`, each run freshly reads all supported GBA payloads;
preview writes nothing and does not use the payload hash cache.

If you already have an [`import roms` audit](IMPORT.md), reuse its zero-filled
candidate list instead of scanning every ROM again:

```bash
./romcurator roms clean-zero --systems gba --from-report /tmp/gba-rom-plan.json
./romcurator roms clean-zero --systems gba --from-report /tmp/gba-rom-plan.json --execute
```

The audit must describe the exact configured master GBA directory. Every listed
candidate is freshly verified; already absent files are skipped, and a candidate
that is now nonzero or otherwise unsafe stops cleanup before recycling begins.
ZIPs containing additional files are refused. Newly added zero-filled ROMs that
are absent from the audit require a full scan.

Execution rechecks file identity and payload, creates an exclusive copy in
`RECYCLE_BIN/zero-filled-TIMESTAMP/gba/`, and verifies its SHA-256 before removing
the library copy. A `result.json` journal records completed operations and any
partial failure. Nothing is permanently deleted. A copy failure preserves the
source. Gamelists, media and inventory are not changed; refresh inventory with
`inventory update --systems gba` afterward. Existing XML entries for recycled ROMs
remain for separate review.

## roms zip

Compress uncompressed single-file ROMs (.nes, .sfc, .gba, etc.) into individual .zip archives in place. The original is moved to the recycle bin after the zip is verified.

```bash
python3 romcurator.py roms zip  # dry-run all systems
python3 romcurator.py roms zip --system gba  # dry-run one system
python3 romcurator.py roms zip --execute  # actually zip
```

CD-ROM formats (.bin/.cue, .iso, .img) are intentionally skipped — they involve companion files and need manual handling. After execution, refresh the catalog as described in [Inventory](INVENTORY.md#first-catalog-and-later-updates).

## roms dedup

Identify duplicate ROMs (same title, multiple regions or variants) using inventory database metadata, and move the lower-priority copies to the recycle bin.

```bash
python3 romcurator.py roms dedup  # dry-run all systems
python3 romcurator.py roms dedup --system snes  # dry-run one system
python3 romcurator.py roms dedup --preferred-regions USA Europe Japan --execute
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
python3 romcurator.py roms dedup --system snes --romm-dupes  # report only
python3 romcurator.py roms dedup --system snes --romm-dupes --execute # also move losers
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

Requires `metadata refresh` to have been run so the `igdb_id` field is populated.

## roms check-zips

Verify that ZIP archives contain files matching the expected system extensions.
Useful after bulk-importing ROMs to catch misplaced files (e.g. `.gbc` ROMs
zipped into the `gb/` folder).

```bash
python3 romcurator.py roms check-zips  # check all systems with extension rules
python3 romcurator.py roms check-zips --systems gb,gbc,gba  # check specific systems
python3 romcurator.py roms check-zips --verbose  # also show OK systems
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

## roms playlists

Generate `.m3u` playlist files for multi-disc games. The tool reads the
inventory database for ROMs that have a disc tag (`Disc 1`, `Side A`, `Tape 2`,
…) and writes one `.m3u` per game into the system's root folder.

```bash
python3 romcurator.py roms playlists  # dry-run all systems
python3 romcurator.py roms playlists --systems psx,ps2  # dry-run specific systems
python3 romcurator.py roms playlists --execute  # write .m3u files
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

By default this is a filename/size observation, not payload verification. ZIP sizes may differ
for identical ROMs. Matching sizes do not establish that a file is safe to delete.
Use [cartridge payload consolidation](IMPORT.md) for verified ROM identity and import plans.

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

The default comparison prints size mismatches. Add `--detail` to also list same-size and missing files:

```bash
./romcurator roms compare --source /mnt/storage/roms/cps1 --target /mnt/storage/roms/arcade --detail
```

Filter by extension (default: all common ROM extensions):

```bash
./romcurator roms compare --source /mnt/storage/roms/cps1 --target /mnt/storage/roms/arcade --ext zip,7z
```

To verify only **same-name ZIPs with different compressed sizes**, add
`--verify-size-mismatches`. This supports multi-file arcade archives, unlike the
single-cartridge `import roms` workflow:

```bash
./romcurator import compare \
  --source /run/media/erol/STORAGE/games-internal/roms/mame \
  --target /mnt/storage/roms/mame2003-plus \
  --ext zip --verify-size-mismatches \
  --report /tmp/mame2003-plus-size-review.json
```

Every selected ZIP member is fully decompressed and SHA-256 hashed. Matching
requires identical member names (case-sensitive), sizes and content; compression,
ZIP member order, timestamps and comments do not affect equality. Nothing is
extracted to disk or copied between libraries. The report distinguishes identical
members, extra source members, extra target members, changed members and errors.
It retains per-member hashes and lists source-only, target-only and changed names.
Non-ZIP mismatches are skipped. `--ext zip` also excludes `gamelist.xml`, which the
legacy default extension list includes.

Equal-size pairs and unmatched filenames are **not hashed**. Their original
unverified status remains. This mode does not validate a MAME core/version or
parent/clone/BIOS dependencies against a DAT. If the NAS is your validated master,
retain it; differing card archives are evidence to review, not automatic replacements.
The existing `roms check-dat` compares set/archive names, and
`metadata import-arcade` imports metadata; neither checks every ZIP member's
checksum against the XML/DAT. An earlier name match alone is not full romset validation.

`--report` is optional, requires verification mode and must be a new file outside
both folders. It is written privately even though library contents remain unchanged.
Duplicate basenames, including duplicates in separate subdirectories, and symlink
paths are refused in verification mode. Archives are bounded to 256 MiB compressed,
8192 file members, 512 MiB per member and 2 GiB total uncompressed. Unreadable,
encrypted, corrupt or over-limit pairs are reported as errors and return exit
status 1. Ordinary content differences return 0. Add `--detail` for full lists;
without it verification prints a compact summary and up to ten review items.

Typical use: before consolidating separate sub-system folders (`cps1/`, `cps2/`, `neogeo/`) into a single `arcade/` folder, run `roms compare` on each to find missing filenames or size differences. Verify payloads separately before deciding to remove a collection.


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
./romcurator inventory status --systems arcade,mame2003-plus
```
