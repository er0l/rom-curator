# ROM Curator

![ROM Curator](images/rom-curator.png)

ROM Curator is a Python tool for inventorying and exporting curated views of a
large retro ROM archive stored on a NAS.

The current implementation supports safe metadata inventory, system mapping,
device profiles, reporting, manifest-based export builds, ROMM metadata sync,
compatibility filtering, and EmulationStation gamelist generation.
It does not modify ROM files.

## Goals

- Keep one canonical master ROM archive.
- Inventory large ROM libraries safely, including multi-terabyte NAS archives.
- Support target ecosystems such as EmuDeck, R36S/R39 Max, Batocera, and ROMM.
- Normalize system names through a mapping matrix instead of hardcoded folder logic.
- Create curated exports using lightweight manifests (no hardlinks, no data duplication).

## NAS layout and validation

See [NAS archive layout](docs/NAS_LAYOUT.md) for the complete canonical folder
catalog, ROM/media organization, and device export conventions. Run
`python3 romcurator.py mappings --check-nas` to check the configured archive for
unmapped or incorrectly mapped system folders without changing files.

## Media audit and scraping

Use `python3 romcurator.py media-report --systems snes` to inspect local media,
then `python3 romcurator.py scrape-media --systems snes --limit 5` for an offline
missing-media plan. Add `--execute` to download through ROMM and safely
update `gamelist.xml`. Credentials belong in `.env`; see `.env.example` and the
[setup, commands and current limitations](docs/ROMM_MEDIA.md).

```bash
# One inventoried game; preview, then download missing media and update XML
python3 romcurator.py scrape-media --rom 'snes/Game (USA).zip'
python3 romcurator.py scrape-media --rom 'snes/Game (USA).zip' --execute

# Link existing media throughout a system without downloading
python3 romcurator.py gen-gamelist --systems snes --execute
```

An `unlinked` image or video already exists locally but lacks a valid XML
reference. See [media statuses and NAS performance](docs/ROMM_MEDIA.md#understanding-local-media-status)
for status meanings, progress output and troubleshooting.

Run the regression suite with `python3 -m unittest discover -s tests -q`.

## Safety Rules

- Inventory scans do not modify ROM files.
- No files are moved, copied, renamed, or deleted from the ROM archive.
- SQLite metadata is the only thing updated during inventory.
- Export commands only write under the configured exports directory.
- `build` and `sync` dry-run unless `--execute` is passed.
- Destructive export cleanup requires explicit confirmation with `--yes`.

## Current Features

### Inventory

Run a streaming filesystem scan of the configured ROM archive:

```bash
python3 romcurator.py inventory
```

Scope the scan to one or more system folders to pick up changes quickly
without walking the entire archive:

```bash
python3 romcurator.py inventory --systems switch
python3 romcurator.py inventory --systems gba,nes,snes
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

### Incremental Rescans

The inventory database tracks every file in a `scan_state` table:

```sql
scan_state(path, scan_key, last_seen)
```

On later scans, unchanged files are skipped while their `last_seen` timestamp is
updated. If a file disappears from disk, stale rows are removed from both
`roms` and `scan_state` after the scan completes.

### SQLite Scaling

The database layer enables performance-oriented SQLite settings:

```sql
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA temp_store=MEMORY;
PRAGMA mmap_size=30000000000;
```

The database currently uses these tables:

- `roms`
- `scan_state`

Indexes exist for common query paths such as system, title, region, extension,
path, and scan state freshness.

### Filename Parsing

The parser handles common ROM naming tags such as:

```text
Chrono Trigger (USA) (Rev 1).sfc
```

It extracts useful metadata such as:

- title: `Chrono Trigger`
- region: `USA`
- revision: `Rev 1`
- beta/prototype/demo/translation/hack flags

### Reports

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

### System Mapping Matrix

System aliases live in:

```text
mappings/systems.yaml
```

Print and validate the mapping matrix:

```bash
python3 romcurator.py mappings
```

The matrix maps canonical ROM Curator names to target ecosystem folders:

- NAS
- ROMM
- EmuDeck
- R36S/R39 Max
- Batocera

#### System extension rules

Cartridge-based systems can declare an `extensions` list in `systems.yaml`:

```yaml
gb:
  nas: gb
  extensions: [gb]
gbc:
  nas: gbc
  extensions: [gbc, sgb]
gba:
  nas: gba
  extensions: [gba, agb, mb]
```

This powers the `zip-check` command (see below), which opens ZIP files in each
system folder and flags any inner file whose extension unambiguously belongs to
a different system — catching misplaced ROMs such as `.gbc` files inside `gb/`.

#### Subpath NAS folders

A system's `nas:` entry in `systems.yaml` can be a subpath like
`arcade/mame2003-plus`. Inventory, export, and all other commands resolve it
automatically. When scanning the parent system (`arcade`), its subpath child
is skipped so files are never double-counted. The Batocera layout maps the
child to `mame/mame2003-plus` so it lands in Batocera's expected subfolder.

#### Folder-based systems

Some systems store each game as a subfolder containing multiple files
(e.g. ScummVM data files, DOS games, Switch titles with update packages).
Two flags control how these are handled:

| Flag | Systems | Effect |
|------|---------|--------|
| `folder_based: true` | scummvm, dos, windows, megacd, switch | Game count uses unique subfolders instead of raw file count; exporter exports all files in a subfolder as one unit |
| `subfolder_exclude: true` | scummvm, dos, windows, megacd | Subfolder files are untagged game data — excluded from region breakdown and duplicate detection |

Switch uses `folder_based` only (not `subfolder_exclude`) because its
depth-3 files are the actual ROM with proper No-Intro naming (including
region tags). Only depth-4+ files (`GameName/updates/`) are excluded.

### Device Profiles

Device profile rules live in:

```text
profiles/
```

Current profiles:

- `batocera.yaml`: bartop arcade cabinet — i5-8500T, 1 stick, 12 buttons, wireless keyboard+trackpad
- `steamdeck.yaml`: Steam Deck LCD — EmuDeck, dual analogue + trackpads
- `r36s.yaml`: R36S handheld — 640×480, dual analogue, 100 games/system cap
- `r39max.yaml`: R39 Max handheld — 720×720 square screen, dual analogue
- `odroidgosuper.yaml`: Odroid Go Super — 854×480, dual analogue

Print and validate all profiles:

```bash
python3 romcurator.py profiles
```

Inspect one profile and its target folder aliases:

```bash
python3 romcurator.py profile r36s
```

Profiles drive export planning and manifest generation.

### Export Engine

#### Typical workflow

**Step 1 — Explain** (zero files written, just shows the plan):

```bash
python3 romcurator.py explain r36s
```

Shows a table per system: seen, selected, and how many were skipped by each
filter (region, beta, compat, controls, etc.).  Also shows a metadata preview
(how many image/video/gamelist files would be included with `--with-metadata`
and their total size), a "Space required" total, and a list of systems that
exist on disk but are not yet in the profile.  Good first check before
committing to a build.

**Step 2 — Dry-run build** (still nothing written):

```bash
python3 romcurator.py build r36s
```

Same as `explain` plus the final "Planned entries: N" line.  Use this to
confirm the total count looks right.

**Step 3 — Generate the manifest**:

```bash
python3 romcurator.py build r36s --execute
```

Writes the manifest files (see below).  Safe to re-run after profile changes
— existing files are overwritten in place.

Add `--with-metadata` to also include matching images, videos, and
`gamelist.xml` in the manifest alongside the ROM entries, so `rom-rsync`
transfers them in the same pass:

```bash
python3 romcurator.py build r36s --with-metadata --execute
python3 romcurator.py sync  r36s --with-metadata --execute
```

The metadata scan is read-only; the count and size are shown even in dry-run.
Only files whose title or filename stem matches an exported ROM are included —
orphaned media is excluded.  `explain` always shows the metadata preview so
you can see the impact without running a full build.

**Step 4 — Dry-run rsync** (shows what would transfer, device untouched):

```bash
# SSH
python3 romcurator.py rom-rsync r36s --dest root@192.168.1.100:/recalbox/share/roms
# SD card mounted locally
python3 romcurator.py rom-rsync r36s --dest /run/media/erol/SDCARD/roms
```

**Step 5 — Transfer ROMs to the device**:

```bash
python3 romcurator.py rom-rsync r36s --dest root@192.168.1.100:/recalbox/share/roms --execute
```

**Rebuilding after profile changes**:

```bash
# Re-generate the manifest (overwrites in place — always safe)
python3 romcurator.py build r36s --execute

# Also remove .files for systems you removed from the profile
python3 romcurator.py sync r36s --execute --prune --yes
```

> **Tip:** set `rsync.dest` in the profile yaml once and omit `--dest` on
> every command.  Use `--dest` to override it when you need a different
> target (e.g. SD card vs WiFi).

---

Explain what a profile would export:

```bash
python3 romcurator.py explain r36s
```

Dry-run an export build (shows counts, no files written):

```bash
python3 romcurator.py build r36s
```

Generate the export manifest:

```bash
python3 romcurator.py build r36s --execute
```

The manifest is written under `<exports>/<profile-name>/`:

```text
/mnt/storage/exports/r36s/
  manifest.json          ← profile metadata + per-system summary
  snes.files             ← file list for rsync (paths relative to NAS snes/ folder)
  arcade.files           ← file list for rsync (paths relative to NAS arcade/ folder)
  mame2003-plus.files    ← file list for rsync (paths relative to arcade/mame2003-plus/)
  …
```

`manifest.json` example:

```json
{
  "profile": "r36s",
  "target": "r36s",
  "built_at": "2026-05-27T12:00:00+00:00",
  "systems": {
    "snes":          {"nas_folder": "snes",                "device_folder": "snes", "count": 312},
    "arcade":        {"nas_folder": "arcade",              "device_folder": "mame", "count": 2841},
    "mame2003-plus": {"nas_folder": "arcade/mame2003-plus","device_folder": "mame", "count": 124}
  }
}
```

`rom-rsync` reads the manifest and calls `rsync --files-from` for each system,
sourcing ROMs directly from the NAS — no hardlinks, no data duplication.

The export engine:

- never copies or hardlinks ROM data
- selects one preferred region per title
- skips beta/prototype/hack files unless the profile allows them
- filters by ROMM metadata when `romm-sync` has been run (see below)
- filters by hardware compatibility when compat lists are present (see below)
- honors `max_games_per_system`
- refuses to overwrite conflicting existing files
- supports `--rebuild --yes` for a profile export directory
- supports `sync --prune --yes` for stale exported files

Profile `selection:` keys that drive export filtering:

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `include_beta` | bool | `false` | Include beta ROMs |
| `include_proto` | bool | `false` | Include prototype ROMs |
| `include_hacks` | bool | `false` | Include ROM hacks |
| `include_translations` | bool | `true` | Include fan translations |
| `arcade_dedupe` | bool | `true` | Group MAME clones by parent — export one ROM per unique game |
| `arcade_skip_non_playable` | bool | `true` | Skip mechanical (AWP/fruit machine/pachinko) ROMs. BIOS and device ROMs are always exported regardless — many games depend on them at runtime (e.g. `neogeo.zip` for all Neo Geo games). |
| `arcade_exclude_controls` | list | `[]` | Skip arcade games needing listed MAME control types (e.g. `[wheel, spinner, trackball, lightgun]`). Has no effect until `arcade-import` is run from a full `mame -listxml` source. |
| `mame_versions` | list | *(off)* | Restrict arcade ROMs to machines present in these versioned romsets (e.g. `[mame2003, mame2003-plus]`). Requires `arcade-import --version` for each listed version. Non-arcade systems are unaffected. |
| `year_from` | int | *(off)* | Skip games released before this year. Games with no year data always pass. Can be overridden per-run with `--from YEAR`. |
| `year_to` | int | *(off)* | Skip games released after this year. Games with no year data always pass. Can be overridden per-run with `--to YEAR`. |
| `min_rating` | number | *(off)* | Skip ROMs with a real IGDB score below this value. Unrated ROMs (`total_rating = 0`) and ROMs with no ROMM record always pass. |
| `identified_only` | bool | `false` | Skip ROMs that ROMM considers unidentified. ROMs with no ROMM record always pass. |
| `compat_chip` | string | *(off)* | Enable hardware compatibility filtering using compat lists for this chip (e.g. `rk3326`). |
| `compat_min_playability` | string | `Ok` | Minimum playability level to include. Levels: `Good` > `Ok` > `Ok/Medium` > `Medium` > `Mediocre` > `None`. |
| `compat_include_unlisted` | bool | `true` | Include ROMs with no compatibility entry (unlisted = unpenalised). |
| `compat_unlisted_exclude` | list | `[]` | Systems where only confirmed-compatible ROMs pass — unlisted ROMs are excluded. Use for systems with high compat list coverage (e.g. `[dreamcast, naomi, atomiswave, saturn]`). |

ROMM-based filters require `romm-sync` to have been run first. If the `romm_roms`
table is empty, `min_rating` and `identified_only` have no effect.

Compatibility filters require `compat-import` to have been run first (see below).

### Multi-Disc Game Support

The inventory parser detects disc tags from filenames and stores them in a `disc` column:

```text
Final Fantasy VII (Europe) (Disc 1).cue  →  disc = "(Disc 1)"
Final Fantasy VII (Europe) (Disc 2).cue  →  disc = "(Disc 2)"
```

Supported patterns: `(Disc N)`, `(Disk N)`, `(Side A/B)`, `(Tape N)`, `(Part N)`.

During export, each disc is treated as an independent selection slot, so all discs
of a multi-disc game are included rather than only the first one being picked.

### ROMM Metadata Sync

Fetch and cache ROMM metadata into `inventory.sqlite`:

```bash
python3 romcurator.py romm-sync
python3 romcurator.py romm-sync --reset  # wipe and re-sync
```

ROMM metadata is stored in a `romm_roms` table and joined to the `roms` table
on `(canonical_system, filename)` at query time. ROMM is never queried during
inventory scans or export builds — only when `romm-sync` is explicitly run.

Requires `ROMM_URL` and `ROMM_TOKEN` in a `.env` file at the project root
(copy `.env.example` to `.env` and fill in both values).

Pagination size is configurable in `config.yaml` (default: 200 ROMs per page):

```yaml
romm:
  page_size: 200
```

Cached fields per ROM:

- `name` — ROMM display name
- `total_rating`, `aggregated_rating` — IGDB scores
- `is_identified` — whether ROMM matched this ROM to metadata
- `genres`, `themes`, `game_modes`, `player_count`
- `year`, `hltb_main`, `hltb_main_extra`, `hltb_completionist`
- `sibling_count`, `has_cover`, `regions`, `tags`
- `summary` — IGDB game description
- `developer`, `publisher` — from IGDB involved companies
- `url_cover` — cover image URL (used by `fetch-media`)
- `url_screenshots` — screenshot URLs (used by `fetch-media`)

After a sync, `Unresolved platforms: N` in the output means N ROMM platform
slugs did not match any canonical system in `mappings/layouts/romm.yaml`.
Those ROMs land with `canonical_system = NULL` and are excluded from all
exports and gamelist generation. To fix: add the missing slug to `romm.yaml`.

### RK3326 Hardware Compatibility Filtering

Community-tested compatibility lists for RK3326-based handhelds (R36S, R39 Max,
Odroid Go Super) can be imported and used to filter exports to ROMs that are
known to run acceptably on the hardware.

#### Import compatibility xlsx files

Download compatibility spreadsheets (e.g. from
[GazousGit/R36S-Game-Compatibility-Lists](https://github.com/GazousGit/R36S-Game-Compatibility-Lists))
and import them:

```bash
python3 romcurator.py compat-import Dreamcast.xlsx Saturn.xlsx N64.xlsx
python3 romcurator.py compat-import *.xlsx --chip rk3326
python3 romcurator.py compat-import SomeFile.xlsx --chip rk3326 --system psp
```

Imported YAML files are saved under `mappings/compat/<chip>/`:

```text
mappings/compat/rk3326/
├── atomiswave.yaml   ← matched by ROM filename stem
├── dreamcast.yaml    ← matched by normalised game title
├── n64.yaml
├── naomi.yaml
├── nds.yaml
├── psp.yaml
└── saturn.yaml
```

The importer auto-detects:
- Which system the file covers (from filename keywords)
- Which column contains game names and which contains the ROM identifier
- Whether to match by filename stem (Atomiswave/Naomi) or normalised title
  (Dreamcast/Saturn/N64/PSP/NDS)

Playability levels (highest to lowest): `Good`, `Ok`, `Ok/Medium`, `Medium`,
`Mediocre`, `None`.

#### Enable in a profile

```yaml
selection:
  compat_chip: rk3326
  compat_min_playability: Ok        # include Good and Ok
  compat_include_unlisted: true     # games not in the list are not penalised
  compat_unlisted_exclude:          # strict mode for well-covered systems
    - atomiswave
    - naomi
    - dreamcast
    - saturn
```

With `compat_unlisted_exclude`, only games with a confirmed compatibility entry
pass for those systems — useful when the compat list is comprehensive enough
that an absent entry likely means untested/broken.

The `explain` output includes a **Compat** column showing how many ROMs were
filtered per system.

### gamelist.xml Generation

Generate or update `gamelist.xml` for EmulationStation-compatible frontends
(Batocera, ES-DE, EmuDeck):

```bash
python3 romcurator.py gen-gamelist                              # dry-run all systems
python3 romcurator.py gen-gamelist --systems snes,megadrive,n64 # dry-run specific systems
python3 romcurator.py gen-gamelist --execute                    # write all systems
python3 romcurator.py gen-gamelist --systems snes,n64 --execute # write specific systems
```

The command prints its mode immediately, reports database/XML stages, and shows
ROM/media progress counts and elapsed time during file checks. The final table
includes preserved XML entries, so its entry count can exceed the current
inventory count. Media counts describe games checked in the selected inventory.

Running on the NAS usually reduces filesystem and SQLite access latency compared
with accessing the same library over a network mount. Progress reporting does
not remove that latency; large libraries can still take time to validate media.

For each system, the tool:

1. Queries the inventory database for all ROMs.
2. Resolves media assets from subfolders (see naming conventions below).
3. Pulls metadata from ROMM (name, rating, year, genre, players, description,
   developer, publisher) and from MAME (manufacturer for arcade ROMs).
4. Fills missing text fields while preserving existing user text, attributes,
   custom fields, comments, folder entries, and unrelated games.
5. Writes changed XML atomically to `<system>/gamelist.xml`, with a backup under
   `<system>/.curator-backups/`. Malformed XML and duplicate paths are refused.

ES-DE uses these gamelists for text metadata; its filename-based media tree needs
the separate export integration described in [the scraping guide](docs/ROMM_MEDIA.md).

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

**Subpath systems** (e.g. `mame2003-plus` with `nas: arcade/mame2003-plus`):
Media and `gamelist.xml` are read/written in the **parent** folder (`arcade/`)
per Batocera convention. ROM `<path>` entries are prefixed with the subfolder
name (e.g. `./mame2003-plus/1942.zip`), so both arcade and mame2003-plus
entries coexist in one `arcade/gamelist.xml`.

ROMM metadata is fetched correctly for subpath systems: when the parent folder
is `arcade/`, gen-gamelist also matches `romm_roms` rows with
`canonical_system='arcade'`, so mame2003-plus ROMs receive the same ROMM
descriptions, ratings, and other metadata as standard arcade ROMs.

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

`gen-gamelist` requires `romm-sync` to have been run for ROMM fields to be
populated. Systems with no ROMM sync data still get a valid gamelist from local
media files and MAME data.

### ROMM Media Download

ROMM is the default interface for metadata and media, including PDF manuals and
video files. Only `ROMM_URL` and `ROMM_TOKEN` are required locally. Configure
upstream providers and enabled media types on the ROMM server.

```bash
python3 romcurator.py romm-sync
python3 romcurator.py scrape-media --systems snes --limit 5          # offline plan
python3 romcurator.py scrape-media --systems snes --lookup --limit 5 # current ROMM availability
python3 romcurator.py scrape-media --systems snes --execute --limit 5
```

`fetch-media` uses the same authenticated pipeline, defaulting to covers and
screenshots. Other types can be selected explicitly:

```bash
python3 romcurator.py fetch-media --systems snes
python3 romcurator.py fetch-media --systems snes --types image,video,manual --execute
```

Only live inventoried ROMs are considered. Exact filenames and compatible system
mappings are required; ambiguous associations and known byte-size mismatches are
rejected. Existing valid media is reused across supported naming conventions.
Downloads never overwrite files, and successful acquisitions update gamelists
with backups while preserving user metadata. New image/video/manual names use
full ROM stems and type suffixes. The verified format determines the extension.

Use the same global `--roms` and `--database` overrides for inventory and media
commands when working with an SD card. Plain previews stay offline; `--lookup`
reads current ROMM records but does not start an upstream scan or write local
cache/media/XML. Run an Update Metadata scan in ROMM to populate media it lacks.

```yaml
romm:
  page_size: 200
  media_delay: 0.05
  max_media_bytes: 104857600
```

See [the ROMM workflow](docs/ROMM_MEDIA.md) for setup and current boundaries.
Direct ScreenScraper access remains optional via `--provider screenscraper`.

### Arcade Classification

Import MAME machine metadata and classify arcade ROMs by sub-system:

```bash
python3 romcurator.py arcade-import              # stream from installed mame binary
python3 romcurator.py arcade-import --xml /path/to/mame.xml   # use cached XML file
python3 romcurator.py arcade-import --reset      # wipe mame_machines before importing
```

#### MAME version romset filtering

On lower-end devices (RK3326 and similar) only specific libretro cores work — typically `mame2003_libretro` and `mame2003_plus_libretro`, each of which supports a fixed frozen romset. Import those XMLs under a version label to restrict exports to compatible ROMs only:

```bash
python3 romcurator.py arcade-import --xml mame2003.xml      --version mame2003
python3 romcurator.py arcade-import --xml mame2003-plus.xml --version mame2003-plus
```

Then filter at export time:

```bash
python3 romcurator.py build r36s --mame-versions mame2003,mame2003-plus --execute
```

Or bake the filter into the profile permanently:

```yaml
selection:
  mame_versions: [mame2003, mame2003-plus]
```

`--version` imports only store machine names (lightweight). Full metadata (for `arcade-analyze` stats and control-type filtering) still requires a separate unversioned `arcade-import` from a full MAME XML.

The `r36s`, `r39max`, and `odroidgosuper` profiles include `mame_versions` by default.

Generates a pre-computed `mame.xml` with:

```bash
mame -listxml > /tmp/mame.xml
```

After import, arcade ROMs in the inventory are classified into sub-system buckets:

| Sub-system | Source |
|------------|--------|
| `cps1` | `capcom/cps1.cpp` |
| `cps2` | `capcom/cps2.cpp` |
| `cps3` | `capcom/cps3.cpp` |
| `neogeo` | `neogeo/neogeo.cpp` |
| `naomi` | `sega/naomi.cpp` |
| `naomi2` | `sega/naomi2.cpp` |
| `atomiswave` | `sega/atomiswave.cpp` |
| `mame` | everything else |

**Export routing**: when a profile lists `cps2` (or any other sub-system) as a system, classified arcade ROMs are automatically routed to that folder in the export — without touching or reorganizing the master archive.

Arcade ROMs that don't match a requested sub-system fall back to the `arcade` folder (if `arcade` is in the profile).

Classification is stored in the `arcade_system` column of the `roms` table and the `mame_machines` table. Re-run `arcade-import` to refresh after a MAME update.

#### DAT file storage convention

Store MAME XML DAT files under `mame-xml/` using the libretro core name as the filename:

```text
mame-xml/
├── mame2000.xml        ← MAME 0.37b5
├── mame2003.xml        ← MAME 0.78
├── mame2003-plus.xml   ← MAME 0.78+ (mame2003-plus core)
├── mame2010.xml        ← MAME 0.139
├── mame2014.xml        ← MAME 0.159
├── mame2016.xml        ← MAME 0.174 (arcade only)
└── mame2016-home.xml   ← MAME 0.174 (home systems)
```

DAT files can be plain `.xml`/`.dat` or `.zip` archives containing one — both are accepted by `arcade-import` and `dat-check`.

#### dat-check — identify your romset version

Compare a ROM folder against one or more MAME XML DAT files to identify which version the romset is from. **Read-only — no database changes.**

```bash
python3 romcurator.py dat-check /mnt/storage/roms/arcade mame-xml/mame2016.xml
```

Check against multiple DATs at once for a side-by-side coverage comparison:

```bash
python3 romcurator.py dat-check /mnt/storage/roms/arcade \
    mame-xml/mame2003-plus.xml \
    mame-xml/mame2014.xml \
    mame-xml/mame2016.xml
```

Output columns:

| Column | Meaning |
|--------|---------|
| Machines (total) | Every entry in the DAT — parent ROMs plus all clones. In MAME, most games have many variants (regions, revisions, bootlegs) each with their own ROM file, so this count is much higher than the number of unique games. |
| Parents only | Unique games only — one entry per title, clones excluded. This is the real game count. |
| Matched in folder | How many of the DAT's entries (parents + clones) are physically present in your folder. |
| Folder match | **What % of your folder's files this DAT recognises.** This is the version indicator — the DAT with the highest value is most likely the source your romset came from. 100% means every file in your folder is known to this DAT. |
| Collection % | What % of the DAT's parent games you have. Low % = a small curated selection; 100% = a complete set. |
| Notes | Warnings: identical machine list to another DAT (mislabelled zip), or `← best match` when comparing multiple DATs. |

**Folder match vs Collection %** answer different questions:
- *"Which MAME version is my romset from?"* → look at **Folder match** (highest = source version)
- *"How complete is my collection?"* → look at **Collection %**

Example: a folder with 373 hand-picked games from a mame2016 romset would show ~98% Folder match for mame2016 (almost all files recognised) but only ~3% Collection % (373 out of 10,797 possible parent games).

When multiple DATs are compared, the best-matching one is flagged with `← best match` and a summary line is printed:

```
Best match: mame2016 — 98% of folder files recognised (368 / 373)
```

A perfect match (100% Folder match, 0 unmatched) confirms the folder is a complete romset for that version:

```
│ mame2003-plus │  5257 │  2926 │  5256 │  100% │  100% │
Unmatched in any DAT: 0 files
```

DATs with identical machine lists are automatically flagged (e.g. a mislabelled zip).

Add `--detail` to list files in the folder that are not found in any DAT:

```bash
python3 romcurator.py dat-check /mnt/storage/roms/arcade mame-xml/mame2016.xml --detail
```

## Commands

From the repository root:

```bash
python3 romcurator.py inventory
python3 romcurator.py inventory --systems switch
python3 romcurator.py inventory --systems gba,nes,snes
python3 romcurator.py report
python3 romcurator.py report --systems switch
python3 romcurator.py report --systems switch,ps3
python3 romcurator.py arcade-analyze
python3 romcurator.py arcade-import
python3 romcurator.py arcade-import --xml /path/to/mame.xml
python3 romcurator.py arcade-import --xml mame2003.xml --version mame2003
python3 romcurator.py arcade-import --xml mame2003-plus.xml --version mame2003-plus
python3 romcurator.py mappings
python3 romcurator.py profiles
python3 romcurator.py profile r36s
python3 romcurator.py explain r36s
python3 romcurator.py build r36s
python3 romcurator.py build r36s --execute
python3 romcurator.py build r36s --with-metadata --execute
python3 romcurator.py build r36s --mame-versions mame2003,mame2003-plus --execute
python3 romcurator.py sync r36s --execute --prune --yes
python3 romcurator.py sync r36s --with-metadata --execute
python3 romcurator.py romm-sync
python3 romcurator.py romm-sync --reset
python3 romcurator.py fetch-media
python3 romcurator.py fetch-media snes n64 megadrive
python3 romcurator.py fetch-media --execute
python3 romcurator.py fetch-media snes n64 --execute
python3 romcurator.py gen-gamelist
python3 romcurator.py gen-gamelist --systems snes,megadrive,n64
python3 romcurator.py gen-gamelist --systems snes,n64 --execute
python3 romcurator.py gen-gamelist --execute
python3 romcurator.py compat-import Dreamcast.xlsx Saturn.xlsx
python3 romcurator.py compat-import *.xlsx --chip rk3326
python3 romcurator.py curate-report
python3 romcurator.py curate-report --systems ps2,psp,switch
python3 romcurator.py curate-report --rating-threshold 60 --limit 50
python3 romcurator.py curate-report --top
python3 romcurator.py curate-report --top --systems switch --limit 50
python3 romcurator.py zip-check
python3 romcurator.py zip-check --systems gb,gbc,gba
python3 romcurator.py zip-check --verbose
python3 romcurator.py zip-roms
python3 romcurator.py zip-roms --system gba --execute
python3 romcurator.py dedup-roms
python3 romcurator.py dedup-roms --system snes --execute
python3 romcurator.py clean-media
python3 romcurator.py clean-media --systems snes --execute
python3 romcurator.py clean-media --systems snes,nes --media-folders boxart,wheel --execute
python3 romcurator.py gen-m3u
python3 romcurator.py gen-m3u --systems psx,ps2,dreamcast
python3 romcurator.py gen-m3u --execute
python3 romcurator.py scan-systems
python3 romcurator.py compare-systems r36s
python3 romcurator.py profile-add r36s amiga500,amiga1200
python3 romcurator.py profile-remove r36s megadrive
python3 romcurator.py dat-check /mnt/storage/roms/arcade mame-xml/mame2016.xml
python3 romcurator.py dat-check /mnt/storage/roms/arcade mame-xml/mame2003-plus.xml mame-xml/mame2016.xml
python3 romcurator.py dat-check /mnt/storage/roms/arcade mame-xml/mame2016.xml --detail
python3 romcurator.py folder-check /mnt/storage/roms/cps1 /mnt/storage/roms/arcade
python3 romcurator.py folder-check /mnt/storage/roms/cps1 /mnt/storage/roms/arcade --detail
```

Useful overrides (e.g. for testing against a small sample tree):

```bash
python3 romcurator.py --roms /path/to/roms-test --database /tmp/test.sqlite inventory
python3 romcurator.py --database /tmp/test.sqlite report
python3 romcurator.py --database /tmp/test.sqlite --exports /tmp/exports explain r36s
```

## Configuration

Default config lives at:

```text
config.yaml
```

Important keys:

```yaml
paths:
  roms: /mnt/storage/roms
  database: /mnt/storage/curator/inventory.sqlite
  exports: /mnt/storage/exports
  reports: /mnt/storage/curator/reports
  recycle_bin: /mnt/storage/recycle_bin
  mappings: mappings/systems.yaml
  profiles: profiles

scan:
  incremental: true
  ignore_hidden: true
  follow_symlinks: false

romm:
  page_size: 200       # ROMs per API page during romm-sync
  media_delay: 0.05    # seconds between requests during fetch-media
```

ROMM credentials go in `.env` (never in `config.yaml`):

```bash
cp .env.example .env
# edit .env and set ROMM_URL and ROMM_TOKEN
```

For first tests, point `--roms` at a small sample tree instead of the full NAS
archive.

## Ignored Files

Inventory skips common non-ROM clutter:

- `.DS_Store`
- `Thumbs.db`
- `desktop.ini`
- `._*`
- `.srm`
- `.state`

It also ignores hidden directories and selected non-ROM directories such as:

- `.git`
- `cache`
- `savestates`

## Installation

Python 3.11+ is recommended.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Dependencies:

- PyYAML
- rich
- httpx (required for `romm-sync` and `fetch-media`)
- python-dotenv (required for `romm-sync` and `fetch-media`)
- openpyxl (required for `compat-import`)

## Project Layout

```text
rom-curator/
├── romcurator.py           ← entry point
├── config.yaml             ← paths, scan settings, ROMM config
├── requirements.txt
├── .env.example            ← copy to .env, add ROMM_URL and ROMM_TOKEN
├── core/
│   ├── arcade.py           ← MAME XML parser, arcade sub-system classifier
│   ├── compat.py           ← RK3326 compatibility list loader and filter
│   ├── compat_import.py    ← xlsx compatibility list importer
│   ├── curate_report.py    ← low-value ROM report using cached ROMM metadata
│   ├── database.py         ← SQLite layer (roms, mame_machines, romm_roms)
│   ├── dat_check.py        ← compare ROM folder against MAME XML DAT files
│   ├── exporter.py         ← export plan, manifest generation, arcade dedup
│   ├── folder_check.py     ← compare two ROM folders for duplicate detection
│   ├── inventory.py        ← scan orchestration
│   ├── mappings.py         ← systems.yaml loader and layout file loader
│   ├── parser.py           ← No-Intro/Redump filename parser
│   ├── profiles.py         ← profile loader and screen-fit display
│   ├── reporting.py        ← inventory and arcade reports
│   ├── romm_sync.py        ← ROMM API sync (metadata + media URLs)
│   ├── scanner.py          ← streaming filesystem walker
│   └── system_sync.py      ← system folder discovery and profile comparison
├── tools/
│   ├── clean_media.py      ← remove orphaned media/image/video files
│   ├── dedup_roms.py       ← move duplicate-region ROMs to recycle bin
│   ├── fetch_media.py      ← download missing covers/screenshots from ROMM
│   ├── gen_gamelist.py     ← generate gamelist.xml for EmulationStation
│   ├── gen_m3u.py          ← generate .m3u playlists for multi-disc games
│   ├── zip_check.py        ← validate ZIP contents match expected system extensions
│   └── zip_roms.py         ← compress uncompressed ROMs to zip
├── mappings/
│   ├── systems.yaml        ← canonical system → NAS folder name + display metadata
│   ├── layouts/            ← per-target folder aliases
│   │   ├── batocera.yaml
│   │   ├── emudeck.yaml
│   │   ├── r36s.yaml
│   │   └── romm.yaml
│   └── compat/             ← hardware compatibility lists
│       └── rk3326/         ← RK3326-based handhelds (R36S, R39 Max, Odroid Go Super)
│           ├── atomiswave.yaml
│           ├── dreamcast.yaml
│           ├── n64.yaml
│           ├── naomi.yaml
│           ├── nds.yaml
│           ├── psp.yaml
│           └── saturn.yaml
├── mame-xml/               ← MAME XML DAT files (named by libretro core)
├── profiles/
│   ├── batocera.yaml
│   ├── odroidgosuper.yaml
│   ├── r36s.yaml
│   ├── r39max.yaml
│   └── steamdeck.yaml
└── config/
    └── excluded_extensions.yaml  ← non-ROM extensions skipped by scanner
```

### Archive Maintenance Tools

These commands modify the NAS source archive. They are **dry-run only** by default and require `--execute` to make real changes. Files are always moved to the recycle bin rather than deleted.

#### zip-roms

Compress uncompressed single-file ROMs (.nes, .sfc, .gba, etc.) into individual .zip archives in place. The original is moved to the recycle bin after the zip is verified.

```bash
python3 romcurator.py zip-roms               # dry-run all systems
python3 romcurator.py zip-roms --system gba  # dry-run one system
python3 romcurator.py zip-roms --execute     # actually zip
```

CD-ROM formats (.bin/.cue, .iso, .img) are intentionally skipped — they involve companion files and need manual handling. After execution, re-run `inventory` to update the database.

#### dedup-roms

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

Run `inventory` to rebuild the database after execution.

##### ROMM cross-title duplicates (`--romm-dupes`)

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

#### rename-media

Rename media files that carry old No-Intro / GoodTools region tags in their
name so they match the current ROM naming convention.

```bash
python3 romcurator.py rename-media                            # dry-run all systems
python3 romcurator.py rename-media --systems snes             # dry-run one system
python3 romcurator.py rename-media --systems snes --execute   # apply renames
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

Subpath systems (e.g. `--systems mame2003-plus`) resolve to the parent media
folder (`arcade/`) automatically.

#### normalize-media

Consolidate scattered media subfolders (`wheel/`, `boxart/`, `snap/`, etc.)
into the two canonical Batocera folders (`images/` and `videos/`) using the
scraper-suffix naming convention:

```bash
python3 romcurator.py normalize-media                         # dry-run all systems
python3 romcurator.py normalize-media --systems snes          # dry-run one system
python3 romcurator.py normalize-media --execute               # apply moves

# Also rename plain-stem files already in images/videos to add the suffix
python3 romcurator.py normalize-media --rename-inline --execute

# Also move superseded source files where the destination already exists
python3 romcurator.py normalize-media --clean-superseded --execute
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
`normalize-media` detects these by checking file extensions inside `videos/`
and proposes moving them to `images/{title}-thumb.png`.

Subpath systems (e.g. `--systems mame2003-plus`) resolve to the parent media
folder (`arcade/`) automatically.

#### clean-media

Remove orphaned media files — images, videos, boxart, wheel art, and other
scraper assets — whose corresponding ROM no longer exists in the inventory.

```bash
python3 romcurator.py clean-media                            # dry-run all systems
python3 romcurator.py clean-media --systems snes             # dry-run one system
python3 romcurator.py clean-media --systems snes,nes --execute
python3 romcurator.py clean-media --media-folders boxart,wheel --execute

# Also remove plain-stem files shadowed by suffix-style versions
python3 romcurator.py clean-media --superseded --execute
# Remove JPG files that have a PNG counterpart (prefer lossless)
python3 romcurator.py clean-media --prefer-png --execute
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
they are not orphaned, but they are never picked up by gen-gamelist.

`--prefer-png` removes JPG/JPEG files that have an identical-stem PNG in the
same folder (e.g. `1942-image.jpg` when `1942-image.png` exists).  JPG files
with no PNG counterpart are left untouched.

System files (`Thumbs.db`, `.DS_Store`, `gamelist.xml`, etc.) are always skipped.

Subpath systems (e.g. `--systems mame2003-plus`) resolve to the parent media
folder (`arcade/`) automatically.

Run `inventory --systems <system>` first to ensure the database is up to date
before executing, so recently added ROMs are not incorrectly flagged.

#### gen-m3u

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

#### curate-report

Surface low-value ROMs by size — or, with `--top`, best-rated games — using
cached ROMM/IGDB metadata. **Read-only — no files are moved or modified.**

```bash
python3 romcurator.py curate-report                        # full sweep, low-value mode
python3 romcurator.py curate-report --systems ps2,psp       # scoped, faster
python3 romcurator.py curate-report --rating-threshold 60 --limit 50

python3 romcurator.py curate-report --top                   # best-rated games instead
python3 romcurator.py curate-report --top --systems switch --limit 50
python3 romcurator.py curate-report --top --rating-threshold 90   # only the very best
```

For each system, every ROM/game is checked against `romm_roms`. Default mode
flags removal candidates:

| Reason | Meaning |
|---|---|
| `no ROMM match` | No `romm_roms` record at all for this file |
| `unidentified` | ROMM has a record but could not match it to IGDB metadata |
| `low rating (N)` | Identified with a real IGDB `total_rating` below `--rating-threshold` (default 50). `total_rating = 0` (ROMM's "no votes yet" placeholder) is never treated as a low score. |

Candidates are listed largest-first per system with a per-system subtotal and
a grand total of potential space savings.

`--top` flips the criteria and the sort order: only ROMs ROMM identified with
a real `total_rating` at or above `--rating-threshold` (default **80** in
this mode) are shown, sorted highest-rated first — a quick way to see what's
actually worth keeping or prioritising for a device build.

Both modes are capped at `--limit` per system (default 25).

**Multi-disc games** on flat (non-folder-based) systems are grouped by title
so a game's `.iso`/`.chd`/`.cso` disc files are shown as one item with a
combined size ("2 files (multi-disc)"), not one row per disc. Companion
files (`.m3u`, `.cue`, `.gdi`, `.sub`, `.sbi`, `.mds`) are excluded entirely
— ROMM matches each disc and the `.m3u` playlist as separate records with
the same rating, which would otherwise pollute the list with near-zero-size
duplicate "games".

**Folder-based systems** (switch, scummvm, dos, dreamcast, saturn, windows,
megacd) are supported — each game's subfolder (ROM + updates/DLC) is grouped
and summed as one item, and matched against ROMM by folder/title name rather
than raw filename, since that's how ROMM stores `fs_name` for these platforms
(the same approach `gen-gamelist` uses).

**Arcade/MAME sub-systems** (`arcade`, `mame2003-plus`, `cps1`, `cps2`, `cps3`,
`neogeo`, `naomi`, `naomi2`, `atomiswave`) are excluded from the default
full sweep in both modes — MAME romsets have essentially no per-file
ROMM/IGDB coverage. Pass `--systems arcade` explicitly to include them anyway
(expect mostly empty results).

Neither mode is a verdict — IGDB rating reflects crowd opinion, not yours.
Low-value mode will flag genuinely good niche/import-only titles right
alongside actual filler; top mode can miss a beloved cult game that never
accumulated IGDB votes. Move entries you agree with to the recycle bin
manually (or with `dedup-roms`/`zip-roms` workflows where applicable) after
reviewing.

Like `report`, output is saved to a timestamped file under `paths.reports`
when configured.

#### zip-check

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

#### Recycle bin

All archive maintenance tools move files to the recycle bin under their
original relative path:

```
<recycle_bin>/roms/<system>/<filename>
```

The recycle bin path is configured under `paths.recycle_bin` in `config.yaml` (default: `/mnt/storage/recycle_bin`).

### Device Sync Tools

#### rom-rsync

Sync curated ROMs from the NAS to a target device — a local SD card mount or a
networked device reachable via SSH.  Uses the manifest produced by
`build <profile> --execute` and calls `rsync --files-from` for each system,
so only the curated ROM files are transferred and no intermediate copies exist.

```bash
# Dry-run (shows what would be transferred, no files sent)
python3 romcurator.py rom-rsync r36s                                                    # uses rsync.dest from profile
python3 romcurator.py rom-rsync r36s --dest root@192.168.1.100:/recalbox/share/roms    # SSH override
python3 romcurator.py rom-rsync r36s --dest /run/media/user/SDCARD/roms                # SD card override

# Actually transfer
python3 romcurator.py rom-rsync r36s --execute

# Transfer only specific systems
python3 romcurator.py rom-rsync r36s --systems snes,gba --execute

# Transfer and remove files on the device not in the manifest (exact mirror)
python3 romcurator.py rom-rsync r36s --delete --execute
```

The manifest must exist (`build <profile> --execute` first).
Each system is transferred with its own rsync call:

```
rsync --files-from=snes.files /mnt/storage/roms/snes/ <dest>/snes/
rsync --files-from=arcade.files /mnt/storage/roms/arcade/ <dest>/mame/
rsync --files-from=mame2003-plus.files /mnt/storage/roms/arcade/mame2003-plus/ <dest>/mame/
```

The destination defaults to `rsync.dest` in the profile yaml — set it once,
then omit `--dest` on every command.  `--dest` always overrides the profile
value when you need a different target (e.g. SD card vs WiFi):

```yaml
# profiles/r36s.yaml
rsync:
  # WiFi / SSH
  # dest: root@192.168.1.100:/recalbox/share/roms
  # SD card inserted into laptop (faster than WiFi on weak handhelds)
  dest: /run/media/erol/SDCARD/roms
```

SSH uses the standard OpenSSH client — `~/.ssh/config` entries, key agents,
and `IdentityFile` directives all work without any extra configuration here.

`--delete` is **opt-in**: without it, extra files already on the device are
left untouched. Enable it when you want the device to mirror the export exactly.

#### nas-curate

After syncing ROMs to a device and playing them, you may delete games you
don't enjoy.  `nas-curate` detects those deletions by comparing the device's
current ROM set against the build manifest, then offers an interactive prompt
to move the corresponding NAS originals to the recycle bin.

```bash
# Dry-run — list candidates without prompting
python3 romcurator.py nas-curate r36s                                                    # uses rsync.dest from profile
python3 romcurator.py nas-curate r36s --source root@192.168.1.100:/recalbox/share/roms  # SSH override
python3 romcurator.py nas-curate r36s --source /run/media/user/SDCARD/roms              # SD card override

# Curate only specific systems
python3 romcurator.py nas-curate r36s --systems arcade,snes

# Interactive curation
python3 romcurator.py nas-curate r36s --execute
python3 romcurator.py nas-curate r36s --systems snes --execute
```

`--source` defaults to `rsync.dest` in the profile yaml — the same path used
by `rom-rsync`, since both tools point at the device's ROM folder.

For each ROM found in the export but missing from the device, the tool shows:

```
[1/42]  [arcade]  1942.zip
  "1942"  (1984 • Shooter • Capcom)
  Move to NAS recycle bin? [y]es / [n]o / [a]ll yes / [q]uit:
```

| Key | Action |
|-----|--------|
| `y` | Move this ROM to the NAS recycle bin |
| `n` | Keep this ROM on the NAS |
| `a` | Move this and all remaining candidates |
| `q` | Stop — keep all remaining candidates |

The tool **never touches the device** — it only moves files on the NAS.
Files are moved to the recycle bin (not permanently deleted) so you can
recover mistakes.

The manifest must exist (`build <profile> --execute` first). Device files are
listed using relative paths (`<device_folder>/<filename>`) matching the
manifest's `device_folder` values, so local and SSH sources compare correctly
regardless of their root path.

### System Discovery

#### scan-systems

Scan the ROM root for subdirectories and compare against `mappings/systems.yaml`:

```bash
python3 romcurator.py scan-systems
```

Reports three categories:

| Category | Meaning |
|----------|---------|
| Known systems — folder present | In mappings and directory exists on disk |
| Known systems — folder absent | Defined in mappings but no directory found |
| Unknown folders | Directory exists but not in mappings — add to mappings or exclude |

Hidden directories (starting with `.`) are skipped automatically via
`scan.ignore_hidden`. Additional folders can be excluded permanently in
`config.yaml`:

```yaml
scan:
  exclude_system_folders: [.curator, .exports]
```

#### compare-systems

Compare discovered system folders against one profile's `include_systems` list:

```bash
python3 romcurator.py compare-systems r36s
```

Shows three categories with ready-to-run hint commands:

| Category | Action hint |
|----------|------------|
| Included (folder present) | Already in sync |
| Not in profile but folder present | `profile-add` hint printed |
| In profile but folder missing | `profile-remove` hint printed |

Use `profile-add` and `profile-remove` to act on the suggestions:

```bash
python3 romcurator.py profile-add r36s amiga500,amiga1200
python3 romcurator.py profile-remove r36s megadrive
```

#### folder-check — find duplicates across folders

Compare a source folder against a target folder to identify which files are already present before consolidating or deleting. **Read-only — no database changes, no files moved.**

```bash
python3 romcurator.py folder-check /mnt/storage/roms/cps1 /mnt/storage/roms/arcade
```

Each file in the source is categorised:

| Category | Meaning |
|----------|---------|
| ✓ Same name + size | Identical file already in target — safe to delete from source |
| ⚠ Same name, different size | Different ROM version (different CRC) — keep both, do not overwrite |
| ✗ Not in target | Only in source — would be lost if source folder is deleted |

Size mismatches are always printed. Add `--detail` to also list safe-to-delete and missing files:

```bash
python3 romcurator.py folder-check /mnt/storage/roms/cps1 /mnt/storage/roms/arcade --detail
```

Filter by extension (default: all common ROM extensions):

```bash
python3 romcurator.py folder-check /mnt/storage/roms/cps1 /mnt/storage/roms/arcade --ext zip,7z
```

Typical use: before consolidating separate sub-system folders (`cps1/`, `cps2/`, `neogeo/`) into a single `arcade/` folder, run `folder-check` on each to confirm all files are already present and flag any version mismatches.
