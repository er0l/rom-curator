# Media naming and cleanup

[Documentation index](README.md) · [Project overview](../README.md)

Preview maintenance actions before changing existing media folders. For ownership-aware audit statuses, start with [metadata audit](ROMM_MEDIA.md).

- [metadata rename-media](#metadata-rename-media)
- [metadata normalize-media](#metadata-normalize-media)
- [metadata clean-media](#metadata-clean-media)
- [metadata cleanup-gamelist](#metadata-cleanup-gamelist)
- [Ownership and cleanup limits](#ownership-and-cleanup-limits)

## metadata rename-media

Rename media files that carry old No-Intro / GoodTools region tags in their
name so they match the current ROM naming convention.

```bash
python3 romcurator.py metadata rename-media  # dry-run all systems
python3 romcurator.py metadata rename-media --systems snes  # dry-run one system
python3 romcurator.py metadata rename-media --systems snes --execute  # apply renames
```

The tool strips trailing `(…)` and `[…]` groups from the file stem while
preserving any scraper suffix:

```
Aladdin (E) [!]-image.jpg  →  Aladdin-image.jpg
7th Saga, The (USA).png    →  7th Saga, The.png
```

Renames are skipped if the destination already exists.  Arcade systems use
short MAME names with no region tags, so the tool correctly proposes 0
renames there.

Explicitly nested NAS mappings resolve to their shared parent media root.
The current top-level `mame2003-plus/` mapping uses its own media directory.

## metadata normalize-media

Consolidate scattered media subfolders (`wheel/`, `boxart/`, `snap/`, etc.)
into the two canonical Batocera folders (`images/` and `videos/`) using the
scraper-suffix naming convention:

```bash
python3 romcurator.py metadata normalize-media  # dry-run all systems
python3 romcurator.py metadata normalize-media --systems snes  # dry-run one system
python3 romcurator.py metadata normalize-media --execute  # apply moves

# Also rename plain-stem files already in images/videos to add the suffix
python3 romcurator.py metadata normalize-media --rename-inline --execute

# Also move superseded source files where the destination already exists
python3 romcurator.py metadata normalize-media --clean-superseded --execute
```

Source → destination mapping:

| Source folder | Destination | Suffix added |
|---|---|---|
| `wheel/` | `images/` | `-marquee` |
| `boxart/` | `images/` | `-image` |
| `snap/` | `videos/` | `-video` |
| `cartart/` | `images/` | `-image` |
| `marquee/` | `images/` | `-marquee` |
| `logos/` | `images/` | `-marquee` |
| `fanarts/` | `images/` | `-fanart` |
| `screenshots/` | `images/` | `-image` |
| `mixart/` | `images/` | `-image` |

`--rename-inline` additionally renames plain-stem files already in `images/`
and `videos/` (e.g. `images/1942.png` → `images/1942-image.png`).

`--clean-superseded` moves source files to the recycle bin when a
suffix-style file for the same title already exists at the destination.

**Misplaced preview images**: some scrapers deposit PNG screenshots into
`videos/` (named `*-video.png`) instead of actual video files.
`metadata normalize-media` detects these by checking file extensions inside `videos/`
and proposes moving them to `images/{title}-thumb.png`.

Explicitly nested NAS mappings resolve to their shared parent media root.
The current top-level `mame2003-plus/` mapping uses its own media directory.

## metadata clean-media

For media copied from differently named card ROMs, first run
[`metadata map-media`](MEDIA.md#map-differently-named-media-before-cleanup).
It verifies raw/ZIP cartridge payload identities and creates NAS-stem media
copies while preserving originals. Review unresolved items before cleanup.

Remove orphaned media files — images, videos, boxart, wheel art, and other
scraper assets — whose corresponding ROM no longer exists in the inventory.

```bash
python3 romcurator.py metadata clean-media  # dry-run all systems
python3 romcurator.py metadata clean-media --systems snes  # dry-run one system
python3 romcurator.py metadata clean-media --systems snes,nes --execute
python3 romcurator.py metadata clean-media --media-folders boxart,wheel --execute

# Also remove plain-stem files shadowed by suffix-style versions
python3 romcurator.py metadata clean-media --superseded --execute
# Remove JPG files that have a PNG counterpart (prefer lossless)
python3 romcurator.py metadata clean-media --prefer-png --execute
```

Scanned subfolders (default, all configurable via `--media-folders`):
`images`, `videos`, `snap`, `boxart`, `wheel`, `cartart`, `mixart`,
`manuals`, `logos`, `fanarts`, `backcovers`, `screenshots`, `marquees`, `media`

Two naming conventions are matched automatically:

| Convention | Example | Matched against |
|---|---|---|
| Full ROM stem | `7th Saga, The (USA).png` | ROM filename stem |
| Scraper suffix | `7th Saga, The-image.png` | Parsed ROM title after stripping `-image`/`-thumb`/`-marquee`/`-video`/… |

`--superseded` additionally flags plain-stem files in `images/` and `videos/`
that are shadowed by a suffix-style version for the same title (e.g.
`drakton.png` when `drakton-image.png` exists).  These files match a ROM so
they are not orphaned. This cleanup heuristic is not proof that the plain-stem
file is unused; enrichment can retain valid explicit XML references to it.

`--prefer-png` removes JPG/JPEG files that have an identical-stem PNG in the
same folder (e.g. `1942-image.jpg` when `1942-image.png` exists).  JPG files
with no PNG counterpart are left untouched.

System files (`Thumbs.db`, `.DS_Store`, `gamelist.xml`, etc.) are always skipped.

Explicitly nested NAS mappings resolve to their shared parent media root.
The current top-level `mame2003-plus/` mapping uses its own media directory.

Run `inventory update --systems <system>` first to ensure the database is up to date
before executing, so recently added ROMs are not incorrectly flagged.

## Ownership and cleanup limits

`metadata clean-media` uses its existing matching heuristics; it is not a full ownership
reconciliation engine. Media reported as unlinked can still belong to a live
game. Review [the audit and safety boundaries](ROMM_MEDIA.md) and generate missing
XML links before deciding what to remove. Removed files use the configured
[recycle bin](ARCHIVE_MAINTENANCE.md#recycle-bin).

## metadata cleanup-gamelist

Consolidate repeated `<game>` entries that point to the same ROM path. This
changes XML only. It does not remove ROMs or media, identify duplicate ROM
payloads, or fetch metadata.

```bash
./romcurator metadata cleanup-gamelist --gamelist /mnt/storage/roms/gba/gamelist.xml --review /tmp/gba-duplicates.json
```

The preview merges identical data and fills missing fields from complementary
entries. Custom elements, attributes, comments, folder entries and unrelated
games are preserved. An entire duplicate group remains untouched when it has
unresolved conflicting values, including personal play data.

The optional review file contains every original entry and each conflict's
`id`, `field`, and `values`. Write a separate JSON object choosing a zero-based
value index for each conflict you have reviewed:

```json
{"conflict-id-from-the-review": 0}
```

Apply the reviewed choices with:

```bash
./romcurator metadata cleanup-gamelist --gamelist /mnt/storage/roms/gba/gamelist.xml --resolutions /tmp/gba-choices.json --review /tmp/gba-resolved-review.json --execute
```

For automatic consolidation without a resolutions file, choose a conflict policy:

```bash
./romcurator metadata cleanup-gamelist --gamelist /mnt/storage/roms/gb/gamelist.xml --conflicts first --review /tmp/gb-automatic-preview.json
./romcurator metadata cleanup-gamelist --gamelist /mnt/storage/roms/gb/gamelist.xml --conflicts first --execute
```

`--conflicts first` keeps the first non-empty value for each field in XML entry
order, filling missing fields from other entries. `--conflicts last` prefers the
last non-empty value instead. These policies resolve every conflicting field,
including personal play data, attributes and custom elements; they do not verify
which game facts are correct. The optional report retains all original entries
and records the chosen values. Explicit `--resolutions` choices override the policy.

Review paths must be new files. The default `--conflicts review` consolidates
only groups with no unresolved conflicting values.
Unknown or changed conflict IDs are rejected. The first entry's
position and ROM path spelling are retained. XML is backed up in the system's
`.curator-backups/` directory, and concurrent XML changes are refused. Reports
may contain personal play history; keep them private. A saved report describes
the plan, not proof of execution; inspect the command result and saved XML.

After cleanup, rerun `metadata enrich` or device reconciliation to enrich entries
that were previously excluded because of duplicate paths.
