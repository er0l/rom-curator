# Media naming and cleanup

[Documentation index](README.md) · [Project overview](../README.md)

Preview maintenance actions before changing existing media folders. For ownership-aware audit statuses, start with [metadata audit](ROMM_MEDIA.md).

- [metadata rename-media](#metadata-rename-media)
- [metadata normalize-media](#metadata-normalize-media)
- [metadata clean-media](#metadata-clean-media)
- [metadata cleanup-gamelist](#metadata-cleanup-gamelist)
- [metadata consolidate-case](#metadata-consolidate-case)
- [metadata consolidate-scummvm](#metadata-consolidate-scummvm)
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
they are not orphaned. Files explicitly referenced by local gamelists are
always retained, including for `--superseded` and `--prefer-png`.

`--prefer-png` removes JPG/JPEG files that have an identical-stem PNG in the
same folder (e.g. `1942-image.jpg` when `1942-image.png` exists).  JPG files
with no PNG counterpart are left untouched.

System files (`Thumbs.db`, `.DS_Store`, `gamelist.xml`, etc.) are always skipped.
References in custom XML fields/attributes and mapped systems sharing the media
root are protected even when filenames differ from ROM names. Unreadable or
malformed gamelists stop cleanup; changed XML requires a fresh preview.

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

## metadata consolidate-case

Resolve `metadata compare` errors such as `Ambiguous path casing:
images/AAAHH!!! Real Monsters-image.png / images/Aaahh!!! Real Monsters-image.png`.
Case-only variants can contain different artwork. Preserve them rather than
assuming that one is redundant:

```bash
./romcurator metadata consolidate-case \
  --target /mnt/storage/roms/megadrive \
  --report /tmp/megadrive-media-case-preview.json

./romcurator metadata consolidate-case \
  --target /mnt/storage/roms/megadrive --execute
```

Pass one system directory, not the parent ROM root. Preview changes no library
files; the optional private JSON report must be a new file outside that directory.
Each execution builds and rechecks a fresh plan.

For each collision, the command keeps the filename referenced by `gamelist.xml`
and renames unreferenced variants to available `-case-alt-N` names. Custom XML
fields and attributes are checked too. If no variant is referenced, the first
filename in lexical order is kept. Every media payload is preserved, and XML is
never rewritten. The command does not choose artwork quality or media roles.

Multiple referenced variants, directory collisions, collisions beneath conflicting
directories and non-media collisions require separate review and remain blocked.
Safe groups can still be processed; any blocked groups return exit status 1.
Malformed/changing XML and symlink paths are refused. Hidden and personal-save
directories are excluded.

Execution requires hard-link support in the media directory. It publishes each
new name without overwrite, verifies SHA-256 read-back, then removes the old name.
A private `.curator-backups/media-case-TIMESTAMP.json` journal records the original
and new paths. A failure preserves original payloads and records partial progress;
both old and new names can remain if verification or an XML change interrupts
the operation. Review the journal before retrying. Do not run other media/XML
writers concurrently. To undo a completed rename, use the journal's source/target
paths, checking for occupied destinations first; restoring old names reintroduces
the original casing conflict.

After consolidation, rerun `metadata compare` and copy missing media as usual.
The alternatives are intentionally unreferenced: do not automatically recycle them
just because a later orphan-cleanup preview lists them.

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

## metadata consolidate-scummvm

Use ScummVM itself to detect extracted games before consolidating a mixed
`.svm`/`.scummvm` collection. A filename, label or shared game ID alone does not
prove that folders contain the same version. This workflow writes launchers and
XML; it does not move, extract or delete game data, archives, saves or media.

Install a ScummVM executable, or supply its path with `--scummvm`. Detection uses
`--detect` and an isolated temporary configuration for `--add`; your normal
ScummVM configuration is unchanged. No games or GUI are started. Detection is
limited by the engines and versions supported by that executable. Unknown
variants, multiple matches, timeouts and case-colliding game directories remain
for review. Archive-only folders are not extracted or assumed ready to launch.
Top-level media directories, auxiliary directories beginning with `_`, hidden
management directories and the generated `launchers/` directory are not game
candidates.

Preview portable Libretro hooks and save a new plan outside the system directory:

```bash
./romcurator metadata consolidate-scummvm --target /mnt/storage/roms/scummvm --report /tmp/scummvm-plan.json --format libretro
```

For UnofficialOS standalone command launchers, provide the game-data path **as
seen on that device**, rather than the NAS mount path:

```bash
./romcurator metadata consolidate-scummvm --target /mnt/storage/roms/scummvm --report /tmp/scummvm-uos-plan.json --format unofficialos --device-root /storage/roms/scummvm
```

`--format libretro` (the default) places a `.scummvm` hook containing the detected
`engine:gameid` in the canonical game folder. `--format unofficialos` creates
command-style hooks under `launchers/`, with quoted device paths and detected
IDs. This changes launcher format, not data layout. Deploy the generated
launchers, referenced game data and metadata together, using the layout expected
by the destination firmware. The workflow does not configure that firmware or
prove that its installed ScummVM version supports every detected game.

Folders are grouped as identical copies only when detection metadata agrees and
all non-launcher files have the same relative names, sizes and SHA-256 contents.
Different layouts, compression, documentation or data remain separate. Full
hashing is performed only for duplicate candidates with matching manifests;
it can take time on a NAS. A group prefers a folder with an existing nested
launcher, then lexical ordering. The alternative folders remain intact.

The plan includes detected identities and variants, file fingerprints, verified
duplicate groups, proposed launcher contents, retirements and XML mappings.
Existing XML attributes, personal fields and custom elements are transferred
when they agree or fill gaps. Conflicting fields block that group's changes by
default. To explicitly keep the first non-empty value for conflicts, generate a
new preview with `--conflicts first` and review it. Missing folder associations
are never guessed from similar titles.

Revalidate a saved plan without writing, then apply it:

```bash
./romcurator metadata consolidate-scummvm --plan /tmp/scummvm-plan.json
./romcurator metadata consolidate-scummvm --plan /tmp/scummvm-plan.json --execute
./romcurator metadata enrich --systems scummvm --offline --execute
```

Pass the same `--scummvm /path/to/scummvm` when using a non-default executable.
Execution repeats detection and snapshot checks and rejects changed actions,
identities, file fingerprints or other operative plan fields. Diagnostic text
can vary between detector runs. Apply mode cannot be combined with preview options. Regenerate the plan
if the library, detector version or desired policy changes. Existing unexpected
output paths are never overwritten.

Before publication, originals are copied and verified in
`.curator-backups/scummvm-TIMESTAMP/`. Retired launchers are also retained under
`paths.recycle_bin/scummvm-launchers-TIMESTAMP/`; the configured recycle bin
must exist outside the system directory. The global `--recycle-bin PATH` option
can override it. The operation writes canonical hooks,
rewrites the associated XML paths, and publishes `.curator-scummvm.json`.
Retired launchers are removed only after their backups and replacements exist.
Unresolved legacy launchers remain visible in the manifest for review.
Enrichment, media audit, ROMM completion and export selection use this manifest
so nested hooks are games while internal data files are not. Exports include
the selected hooks and their inventoried owned data; unlisted folder copies
stay on the NAS. Unresolved launcher ownership must be reviewed before export.
Modified or missing manifest hooks are reported rather than silently rediscovered.

A `result.json` journal in the backup directory records completed changes.
Failures can leave a partial set of new hooks, but originals remain in that
backup; review its journal before restoring or retrying. There is no automatic
rollback command. Original game folders and their data are retained even after
successful launcher consolidation. Removing duplicate data is a separate task.
