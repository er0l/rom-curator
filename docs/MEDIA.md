# Media audit, downloads and gamelists

[Documentation index](README.md) · [Project overview](../README.md)

Keep images, manuals, videos and frontend XML alongside the NAS ROM library.

For everyday use, [media complete](WORKFLOWS.md#complete-media) handles inventory,
downloads and XML in one workflow. The individual commands below remain available.

- [Choose a workflow](#choose-a-workflow)
- [Audit and fill missing media](#audit-and-fill-missing-media)
- [gamelist.xml Generation](#gamelistxml-generation)
- [Covers and screenshots](#covers-and-screenshots)
- [Cleanup and frontend layout](#cleanup-and-frontend-layout)

## Choose a workflow

| Task | Command | Detailed guide |
| --- | --- | --- |
| Check missing, unlinked or invalid media | `metadata audit` | [ROMM media audit](ROMM_MEDIA.md) |
| Preview or download missing media | `scrape fetch` | [ROMM provider and lookup](ROMM_MEDIA.md) |
| Fetch covers and screenshots through ROMM | `scrape fetch-romm` | [Covers and screenshots](#covers-and-screenshots) |
| Generate/enrich XML, with local-first media and ROMM fallback | `metadata enrich` | [Gamelist generation](#gamelistxml-generation) |
| Rename, normalize or recycle media | Maintenance commands | [Media maintenance](MEDIA_MAINTENANCE.md) |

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
