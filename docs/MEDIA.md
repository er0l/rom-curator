# Media audit, downloads and gamelists

[Documentation index](README.md) · [Project overview](../README.md)

Keep images, manuals, videos and frontend XML alongside the NAS ROM library.

For everyday use, [media complete](WORKFLOWS.md#complete-media) handles inventory,
downloads and XML in one workflow. The individual commands below remain available.

- [Choose a workflow](#choose-a-workflow)
- [Compare and copy missing media](#compare-and-copy-missing-media)
- [Map differently named media before cleanup](#map-differently-named-media-before-cleanup)
- [Audit and fill missing media](#audit-and-fill-missing-media)
- [gamelist.xml Generation](#gamelistxml-generation)
- [Covers and screenshots](#covers-and-screenshots)
- [Cleanup and frontend layout](#cleanup-and-frontend-layout)

If enrichment stops with `Duplicate game path in gamelist`, follow the
[FAQ recovery steps](FAQ.md#why-does-metadata-enrich-report-a-duplicate-game-path)
to consolidate repeated XML entries, then rerun enrichment.

ScummVM enrichment uses the consolidation manifest when present, or top-level
`.svm`/`.scummvm` launchers otherwise, instead of individual game data files. See the
[ScummVM FAQ](FAQ.md#why-does-scummvm-enrichment-report-thousands-of-games) for
folder resolution, warnings and repair of older generated XML.

## Choose a workflow

| Task | Command | Detailed guide |
| --- | --- | --- |
| Check missing, unlinked or invalid media | `metadata audit` | [ROMM media audit](ROMM_MEDIA.md) |
| Compare two media trees and copy missing files | `metadata compare --source PATH --target PATH` | [Media consolidation](#compare-and-copy-missing-media) |
| Resolve case-only filename collisions while preserving artwork | `metadata consolidate-case --target SYSTEM_DIR` | [Case consolidation](MEDIA_MAINTENANCE.md#metadata-consolidate-case) |
| Rescue copied media whose card ROM names differ from NAS ZIP names | `metadata map-media --system SYSTEM --source PATH --target PATH` | [Media rescue](#map-differently-named-media-before-cleanup) |
| Preview or download missing media | `scrape fetch` | [ROMM provider and lookup](ROMM_MEDIA.md) |
| Fetch covers and screenshots through ROMM | `scrape fetch-romm` | [Covers and screenshots](#covers-and-screenshots) |
| Generate/enrich XML, with local-first media and ROMM fallback | `metadata enrich` | [Gamelist generation](#gamelistxml-generation) |
| Rename, normalize or recycle media | Maintenance commands | [Media maintenance](MEDIA_MAINTENANCE.md) |

## Compare and copy missing media

Compare local media folders without a device profile, inventory database,
gamelist or provider connection. Pass two existing system directories, ROM roots
with identical system-folder names, or individual media directories. Matching
uses the complete relative path, including nested directories and filename case;
it does not flatten basenames or translate device aliases or media layouts.

```bash
# Preview a system and list individual files
./romcurator metadata compare --source /media/card/roms/gba --target /mnt/storage/roms/gba --detail

# Copy only missing files after reviewing the comparison
./romcurator metadata compare --source /media/card/roms/gba --target /mnt/storage/roms/gba --execute

# Or compare individual media directories
./romcurator metadata compare --source /media/card/roms/gba/images --target /mnt/storage/roms/gba/images --detail
```

| Result | Behavior |
| --- | --- |
| Identical contents | Same relative path and SHA-256; no copy |
| Different contents | Same path but different size or SHA-256, including equal-size differences; retain the target |
| Missing from target | Propose a copy; `--execute` creates needed subdirectories and copies the file |
| Only in target | Retain the file |
| Blocked path | A directory/file obstruction or different path casing prevents copying; report and skip it |

The command prints how many media files it found on each side. If the source
count is zero, check that the selected path contains actual media files;
empty `images/` or `videos/` directories alone produce no comparison entries.

Supported extensions are PNG, JPG/JPEG, WebP, GIF, BMP, SVG, AVIF, MP4, AVI, MKV,
WebM, MOV and PDF, case-insensitively. These files are considered anywhere beneath
the supplied roots; select a media subdirectory to limit the scope. Hidden paths
(including `.curator-backups`) and `save`, `saves`, `states`, `savestates` and `savegames`
directories are excluded. ROM payloads, XML (including `gamelist.xml`), databases
and other file types are excluded. Matching bytes do not certify a valid or
playable image/video/manual; the command copies files without format conversion.

Preview writes no files. Execution rechecks source observations, stages and
SHA-256-verifies each copy, then publishes it without replacing an existing path.
Read-back verification uses the staging file's original open handle so cached
pathname timestamps on CIFS/SMB shares do not cause false change errors.
The source stays unchanged. Existing directories must be separate and must not
contain one another; symlink roots, traversed directories and selected files are
refused. Casing collisions inside either tree stop comparison before copying.
Publication requires hard-link support on the target filesystem, as with the
existing incoming media workflow; unsupported publication fails without exposing
a partial final file.

For `Ambiguous path casing`, preview `metadata consolidate-case --target
/mnt/storage/roms/gba`, then add `--execute` to rename unreferenced alternatives
while preserving current gamelist links and every media payload. Use the affected
system directory and see [case consolidation](MEDIA_MAINTENANCE.md#metadata-consolidate-case)
for blocked cases and journals.

Differences are normal comparison results. Blocked paths return exit status 1;
other unblocked missing files can still be copied. A later copy failure also
returns 1 and retains completed copies, printed as `COPIED` paths. Rerun to compare
current state and copy any remaining files. Nothing is deleted or overwritten.

Generate or update XML separately once the files are consolidated:

```bash
./romcurator metadata enrich --systems gba --offline
./romcurator metadata enrich --systems gba --offline --execute
```

After linking media, preview orphan cleanup against the refreshed ROM inventory:

If those files came from differently named card ROMs, first run the
[media-mapping step](#map-differently-named-media-before-cleanup) below. A filename
mismatch alone does not establish that downloaded artwork is unwanted.

```bash
./romcurator metadata clean-media --systems gba --media-folders images,videos,manuals
./romcurator metadata clean-media --systems gba --media-folders images,videos,manuals --execute
```

Replace `gba` with the system you consolidated, such as `cps2`. Enrichment
refreshes the ROM-file index used by cleanup, so a separate inventory scan is
not needed between these steps. The cleanup execution moves candidates into
the configured recycle bin. Review the preview first: this legacy cleanup checks
flat-folder filenames against ROM stems/titles and does not prove that an
arbitrarily named or XML-referenced asset is orphaned. Leave `--superseded` and
`--prefer-png` off when the goal is orphan cleanup alone. See
[media cleanup limits](MEDIA_MAINTENANCE.md#ownership-and-cleanup-limits).

For verified game associations, filename differences and missing XML field
imports, use [`import metadata`](DEVICE_RECONCILIATION.md) instead. That workflow
uses a device profile; file comparison makes no claims about which ROM owns an asset.

## Map differently named media before cleanup

Card ROMs such as `Adventure Island II (UE) [!].gb` can be the same game bytes as
a differently named NAS ZIP. Their copied media still uses the card filename,
so filename-based cleanup can incorrectly treat it as orphaned. Use the card's
ROMs and original media to establish the association before cleaning:

```bash
./romcurator metadata map-media --system gb \
  --source /run/media/erol/STORAGE/games-internal/roms/gb \
  --target /mnt/storage/roms/gb \
  --report /tmp/gb-media-map-preview.json --detail
```

Use one canonical `--system`, with its **system directory** on each side. For
Game Gear use `--system gamegear` and the corresponding `gamegear/` directories.
The system needs raw extensions declared in the mappings and must not be
folder-based. No inventory, device profile, provider or existing NAS XML is needed.

The mapper hashes raw cartridges and the decompressed contents of ZIPs, ignoring
outer filenames, internal ZIP names and compression differences. A ZIP must
contain exactly one payload with a declared extension. ROMs are bounded to
64 MiB; empty/zero-filled payloads, corrupt archives, unsupported containers and
different representations/headers remain for review. It does not normalize ROM
headers or infer matches from titles, region tags or fuzzy similarity.

Media ownership comes from the card gamelist when available, or a unique exact
card-ROM stem plus a recognized media folder/suffix. Source paths must stay inside
the system directory. A source ROM must have exactly one byte-identical target
ROM; duplicate target copies are ambiguous. Shared media ownership and competing
different assets are not resolved by first/last-file preference.

The JSON report records verified ROM pairs, proposed destinations, ROM read errors
and per-file review reasons. `remaining_target_orphan_candidates` lists additional
filename-based candidates that the verified mappings did not rescue; it does not
establish permission to remove them. Use a new report filename on every run.

After reviewing, recompute and apply with a new outcome report:

```bash
./romcurator metadata map-media --system gb \
  --source /run/media/erol/STORAGE/games-internal/roms/gb \
  --target /mnt/storage/roms/gb \
  --report /tmp/gb-media-map-applied.json --execute
```

Execution revalidates selected ROM identities and media observations. It creates
verified, non-overwriting copies using the full NAS ROM stem, for example
`images/<NAS ROM stem>-image.png`, `videos/<NAS ROM stem>-video.mp4` and
`manuals/<NAS ROM stem>-manual.pdf`. Thumbnail, marquee, fanart and other supported
artwork roles retain separate suffixes. Nested ROM parent paths are preserved.
If media was already copied by `metadata compare`, an identical local copy is
reused. Existing canonical media containing different bytes is reported as a
conflict. No quality preference or automatic replacement is applied.

Original media stays in place on both card and NAS. ROMs and gamelists are never
rewritten. A failed execution retains completed copies; `COPIED` lines and an
optional failed outcome report list those files. Rerunning recognizes existing
identical canonical copies. Reports and hash calculations are the only preview
outputs; there is no persistent payload cache for this action.

Then generate XML links and review cleanup separately:

```bash
./romcurator metadata enrich --systems gb --offline
./romcurator metadata enrich --systems gb --offline --execute
./romcurator metadata clean-media --systems gb --media-folders images,videos,manuals
```

Keep cleanup in preview until unresolved mappings and remaining candidates have
been reviewed. Only then add `--execute` to the cleanup action. Originals that
remain referenced by custom XML can still be required; the legacy filename
cleaner is not a complete XML ownership checker. The mapper preserves unsupported
media bytes without conversion; linking still depends on the gamelist generator's
supported formats. Full two-way metadata reconciliation remains a separate
[`import metadata`](DEVICE_RECONCILIATION.md) workflow.

## Audit and fill missing media

Run inventory first, then cache ROMM metadata. ROMM is the default provider and
handles upstream scraping. The local tool downloads resources already available
through ROMM; it does not trigger an upstream ROMM rescan.

```bash
python3 romcurator.py inventory update --systems snes
python3 romcurator.py metadata refresh
python3 romcurator.py metadata audit --systems snes --details
python3 romcurator.py scrape fetch --systems snes --lookup
python3 romcurator.py scrape fetch --systems snes --execute
```

To test a single inventoried ROM:

```bash
python3 romcurator.py scrape fetch --rom 'snes/Super Mario World (USA).zip' --lookup
python3 romcurator.py scrape fetch --rom 'snes/Super Mario World (USA).zip' --execute
```

`unlinked` means usable media exists locally but the game's XML reference is
missing or needs updating. Run `metadata enrich` to link it. `missing` means no usable
local asset was found. Invalid and ambiguous assets need review; see the
[full status definitions](ROMM_MEDIA.md).

`scrape fetch` defaults to image, video and manual. Preview is the default;
`--lookup` checks current ROMM availability without local writes, and `--execute`
downloads resources and updates gamelists. Use `--types` to choose resource types.
See [ROMM credentials, server configuration and limits](ROMM_MEDIA.md).
The [direct ScreenScraper adapter](SCRAPING.md) is optional and requires its own
developer credentials.

## gamelist.xml Generation

Generate or update `gamelist.xml` for EmulationStation-compatible frontends
(Batocera, ES-DE, EmuDeck):

```bash
python3 romcurator.py metadata enrich  # dry-run all systems
python3 romcurator.py metadata enrich --systems snes,megadrive,n64 # dry-run specific systems
python3 romcurator.py metadata enrich --execute  # write all systems
python3 romcurator.py metadata enrich --systems snes,n64 --execute # write specific systems
python3 romcurator.py metadata enrich --systems snes --offline --execute # local files/cache only
```

The command prints its mode immediately, reports database/XML stages, and shows
ROM/media progress counts and elapsed time during file checks. The final table
includes preserved XML entries, so its entry count can exceed the current
inventory count. Media counts describe games checked in the selected inventory.

Running on the NAS usually reduces filesystem and SQLite access latency compared
with accessing the same library over a network mount. Progress reporting does
not remove that latency; large libraries can still take time to validate media.

For each system, the tool:

1. Refreshes inventory for the selected systems, including unlisted ROMs.
2. Reads existing XML and prepares new game entries without discarding old entries.
3. Resolves valid explicit media references, recognized media folders and their
   subdirectories. Exact ROM stems take priority; recursive fallback requires a
   unique owner. Ambiguous matches are reported, never guessed.
4. Fills missing text from cached ROMM, MAME and direct-scraper data, while preserving
   existing user text, attributes, custom fields, comments, folders and unrelated games.
5. Only after those local checks, queries ROMM for still-missing media or standard
   text fields (description, rating, release date, developer, publisher, genre, players).
   Valid local assets are linked, never downloaded again. Missing text alone causes
   metadata lookup without downloading local media.
6. Writes changed XML atomically to `<system>/gamelist.xml`, with a backup under
   `<system>/.curator-backups/`. Malformed XML and duplicate paths are refused.

Execution uses ROMM automatically when configured. `--offline` disables all provider
requests; without credentials it also completes using local files/cache only. Preview
always stays offline and uses a disposable inventory. No separate `inventory` or
`metadata refresh` command is required. Shared arcade XML is merged and written once.
Existing entries whose ROM is missing are retained but not scraped. In-root absolute
game/media paths are recognized; user-authored names and metadata are preserved.
Close the frontend before execution so a later frontend save cannot replace these changes.

**EmulationStation compatibility.** Batocera's save code merges XML and its cleanup
code resolves conventional local media names and adds unlisted entries. The NAS
generator follows that XML structure and local-first lookup, while retaining missing
entries and files instead of copying destructive cleanup behavior.
See [Batocera's implementation](https://github.com/batocera-linux/batocera-emulationstation/blob/master/es-app/src/Gamelist.cpp).
Gamelist refresh and scraping are distinct frontend operations; rom-curator combines
local generation with a missing-only ROMM fallback.

ES-DE uses these gamelists for text metadata; its filename-based media tree needs
the [device export adapter](WORKFLOWS.md#device-setup). ES-DE normally reads XML from
its own gamelist root and media by ROM filename, rather than NAS XML media paths.
See the [ES-DE gamelist reference](https://gitlab.com/es-de/emulationstation-de/-/raw/master/INSTALL.md#gamelistxml).

Two media naming conventions are supported automatically. Valid explicit XML
references and exact full-stem names take priority over parsed-title fallbacks;
ambiguous title matches are not chosen automatically.

**Scraper-suffix style** (Batocera / Skyscraper):

```text
images/{title}-image.png      → <image>
images/{title}-thumb.png      → <thumbnail>
images/{title}-marquee.png    → <marquee>
videos/{title}-video.mp4      → <video>
manuals/{stem}-manual.pdf     → <manual>
```

**Plain-stem style** (MAME / ScreenScraper / RetroPie / fetch-media):

```text
images/{stem}.png             → <image>   (fallback after suffix style)
videos/{stem}.mp4             → <video>   (fallback after suffix style)
boxart/{stem}.png             → <image>
wheel/{stem}.png              → <marquee>
marquee/{stem}.png            → <marquee> (fallback)
logos/{stem}.png              → <marquee> (fallback)
snap/{stem}.mp4               → <video>
screenshots/{stem}.png        → <screenshot>
fanarts/{stem}.png            → <fanart>
flyer/{stem}.png              → <fanart>
```

**Legacy subpath systems** (for example the former `nas: arcade/mame2003-plus`):
Media and `gamelist.xml` are read/written in the **parent** folder (`arcade/`)
per Batocera convention. ROM `<path>` entries are prefixed with the subfolder
name (e.g. `./mame2003-plus/1942.zip`), so both arcade and mame2003-plus
entries coexist in one `arcade/gamelist.xml`.

The legacy resolver for a shared `arcade/` root also matches `romm_roms` rows with
`canonical_system='arcade'`, so mame2003-plus ROMs receive the same ROMM
descriptions, ratings, and other metadata as standard arcade ROMs.

The current MAME2003-plus mapping is the separate top-level `mame2003-plus/`
folder. It uses that folder's gamelist and local media. Moving the ROM directory
does not automatically move old XML entries or shared assets; review/migrate
those separately before applying enrichment. Inventory scanning itself never
rewrites them.

Existing XML text takes priority. For missing fields, source priority is:

| Field | Source priority |
|-------|----------------|
| `<name>` | ROMM display name (skipped if raw filename) → cached scraper name → parsed filename title |
| `<desc>` | ROMM IGDB summary → cached scraper description |
| `<rating>` | ROMM IGDB total_rating (0.00–1.00) → cached scraper rating |
| `<releasedate>` | ROMM year → MAME year → cached scraper date |
| `<developer>` | ROMM involved companies → MAME manufacturer → cached scraper developer |
| `<publisher>` | ROMM involved companies → cached scraper publisher |
| `<genre>` | ROMM IGDB genres → cached scraper genre |
| `<players>` | ROMM player_count → cached scraper players |

Cached data is used first. With `--execute` and ROMM credentials, missing fields can
be fetched on demand even without a previous `metadata refresh`. ROMM must already have the
upstream resources; rom-curator does not initiate a server-side scan.

ROMM release dates accept Unix seconds or milliseconds, numeric timestamp strings,
ISO dates and year values. Both XML export paths reject implausible cached years.
Only a year is retained in the cache, so exported dates use January 1 of that year.

For recovery from an older run that introduced invalid release dates, use the
one-time repair helper with the backup from before that run:

```bash
python3 -m tools.repair_release_dates --system snes \
  --backup /path/to/.curator-backups/gamelist-TIMESTAMP.xml \
  --gamelist /path/to/gamelist.xml
```

The default is an offline preview. Add `--execute` to fetch fresh ROMM metadata
and repair only invalid dates that were absent in that backup. Other fields and
existing dates are preserved. Dates without a valid ROMM source are cleared;
the current XML is backed up before writing. A failed request prevents the XML
write. Run `metadata refresh` afterwards to refresh older cached years as well.

## Covers and screenshots

`scrape fetch-romm` uses the same authenticated ROMM pipeline as `scrape fetch`, with
covers and screenshots as the default types:

```bash
python3 romcurator.py scrape fetch-romm --systems snes
python3 romcurator.py scrape fetch-romm --systems snes --execute
python3 romcurator.py scrape fetch-romm --rom 'snes/Super Mario World (USA).zip' --types image,video,manual --execute
```

It considers live inventoried ROMs, reuses valid local media and never overwrites
existing files. Exact filenames and compatible system mappings are required;
ambiguous matches and known size mismatches are refused. See
[ROMM setup and download limits](ROMM_MEDIA.md) for shared behavior.

## Cleanup and frontend layout

Use [media maintenance](MEDIA_MAINTENANCE.md) to preview naming changes and cleanup.
An unlinked file is not automatically an orphan. Check ownership and XML first.
The [NAS layout guide](NAS_LAYOUT.md) explains where shared media belongs;
[ROMM media documentation](ROMM_MEDIA.md) covers ES-DE's separate filename-based
media tree and the current export limitations.
