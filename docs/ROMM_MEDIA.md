# Media acquisition through ROMM

[Documentation index](README.md) · [Project overview](../README.md) · [Media workflow](MEDIA.md)

ROMM is rom-curator's default interface for text metadata and game media. ROMM
handles upstream providers such as ScreenScraper, IGDB and LaunchBox; rom-curator
downloads the resources ROMM has stored and integrates them into the NAS library.
Direct ScreenScraper access remains optional and is never an automatic fallback.

## Credentials

Only these variables are required in rom-curator's ignored `.env`:

```dotenv
ROMM_URL=https://your-romm-instance.example.com
ROMM_TOKEN=your_token_here
```

The token needs read access to ROM metadata and resource files. Upstream provider
credentials belong on the ROMM server. Official ROMM Docker images supply ROMM's
ScreenScraper developer credentials, so personal ScreenScraper credentials can be
configured there without obtaining a developer ID for rom-curator.

The proxy integration was checked against ROMM 5.5.2, including authenticated
cover and screenshot downloads. Manual/video downloads are covered by mocked
HTTP tests; availability depends on each game's resources in your ROMM library.

## Populate media in ROMM

ROMM's own `config.yml` controls upstream media acquisition:

```yaml
scan:
  media:
    - box2d
    - screenshot
    - manual
    - video
```

Optionally include `marquee` or `logo` for logo artwork, and use
`video_normalized` if preferred instead of ordinary `video`. These settings
belong in the ROMM server configuration, separately from rom-curator's
`config.yaml`.

Changes saved through the live ROMM settings API take effect without a restart.
After enabling a media type, run an **Update Metadata** scan in ROMM for a small
selection of games first. Changing `scan.media` does not fetch resources for
existing entries automatically. A provider can also lack a manual/video for a
particular game. See [ROMM media configuration](https://docs.romm.app/latest/reference/configuration-file/#scanmedia)
and [provider setup](https://docs.romm.app/latest/getting-started/metadata-providers/).

rom-curator's `--lookup` reads current ROMM metadata; it does not initiate an
upstream rescan or contact ScreenScraper directly. This keeps an ordinary local
media check from unexpectedly launching a scan of a shared ROMM library.

## Local workflow

Activate the virtual environment and ensure inventory is current:

```bash
source .venv/bin/activate
python3 romcurator.py inventory update --systems snes
python3 romcurator.py metadata refresh

# Local files and XML references only
python3 romcurator.py metadata audit --systems snes

# Entirely offline: uses synchronized ROMM availability
python3 romcurator.py scrape fetch --systems snes --limit 5

# Read current ROMM availability without writing local files/cache
python3 romcurator.py scrape fetch --systems snes --lookup --limit 5

# Download missing local resources and update XML
python3 romcurator.py scrape fetch --systems snes --execute --limit 5
```

`scrape fetch` defaults to `--provider romm` and `--types image,video,manual`.
Choose from `image,screenshot,marquee,video,manual`:

```bash
python3 romcurator.py scrape fetch --systems snes \
  --types image,screenshot,marquee,video,manual --execute --limit 5
```

To process one game, use an absolute path or a path relative to the configured
ROM root (including its system folder):

```bash
python3 romcurator.py scrape fetch --rom 'snes/Game (USA).zip'
python3 romcurator.py scrape fetch --rom 'snes/Game (USA).zip' --lookup
python3 romcurator.py scrape fetch --rom 'snes/Game (USA).zip' --execute
python3 romcurator.py scrape fetch-romm --rom '/mnt/roms/snes/Game (USA).zip' \
  --types image,video,manual --execute
```

The file must already be inventoried. Its system is inferred from inventory;
if `--systems` is also supplied, the ROM must belong to that selection.
Missing, untracked, ambiguous, symlinked or outside-root paths fail before any
network request or local writes. Other games' XML entries are preserved.
`--rom` also works with the optional direct ScreenScraper provider.

`scrape fetch-romm` uses the same authenticated pipeline. Its default types remain
covers and screenshots for compatibility; pass `--types image,video,manual` to
include other resources. Both commands default to offline previews.

Global options such as `--roms`, `--database` and `--config` precede the command.
`--limit` bounds games requiring media/text processing, not HTTP requests.
`--refresh` refreshes current ROMM records, not upstream providers. It never
replaces existing local media. `--no-gamelist` acquires media without writing XML;
`metadata enrich --execute` can integrate it later using synchronized ROMM metadata.
It now refreshes inventory and uses local media/cache first, with ROMM fallback
for remaining gaps. Add `--offline` for linking and cached text without requests.

## Understanding local media status

| Status | Meaning | Next step |
| --- | --- | --- |
| `linked` | A valid local file is referenced by the game's XML entry. | No acquisition needed. |
| `unlinked` | A valid matching local file exists, but its XML reference is absent or broken. | Link it with `metadata enrich --execute` or `scrape fetch --execute`. |
| `missing` | No usable matching local file was found. | Check ROMM availability with `--lookup`, then acquire with `--execute`. |
| `invalid` | A matching file fails format validation. | Inspect the file; acquisition leaves it untouched. |
| `ambiguous` | Multiple owners or filename casing conflicts prevent safe selection. | Resolve the conflict before retrying. |

`unlinked` does not mean orphaned. It does not require another download.
Both a missing description and missing media can cause a game to be processed.
An offline cache miss does not establish that the provider lacks an asset.
If `--lookup` reports a manual/video unavailable, ROMM currently has no stored
resource for that game. Check the server's enabled media types and run Update
Metadata there. Even with the type enabled, its upstream providers may lack it.

To link all discovered local images and videos in one system without provider
requests or downloads:

```bash
# Refresh inventory first if ROM files have changed
python3 romcurator.py inventory update --systems snes

# Preview local XML integration, then apply it
python3 romcurator.py metadata enrich --systems snes
python3 romcurator.py metadata enrich --systems snes --offline --execute
```

Generation also integrates other supported local media types and fills missing
text from the existing ROMM/MAME/direct-provider caches. It preserves existing
user metadata and unrelated games; it does not remove stale game entries.

## Progress and NAS performance

`scrape fetch` and `scrape fetch-romm` print the mode and selected ROM immediately,
then report inventory, ROM checks and media stages. Single-ROM requests limit
filesystem ownership checks to the game's shared system media root, retaining
sibling checks to avoid ambiguous media associations. They read only that
filename's ROMM cache records.

`metadata enrich` reports database/XML stages, elapsed time and periodic counts
during ROM/media checks, followed by the final summary table. The **Entries**
column includes preserved XML game entries; image/video/metadata counts describe
the current selected inventory. These counts can differ without a failed run.
Existing XML is backed up only when its content changes.

A laptop accessing a mounted NAS performs file checks, media-header reads and
possibly SQLite queries over the network. Running on the NAS avoids much of
that latency. Progress messages identify the current stage; a single blocked
filesystem/database operation can still delay the next update. The command
does not require a different flag when run locally on the NAS: ensure its
configuration uses the paths available on that machine.

## Matching, caching and download behavior

`metadata refresh` now caches ROMM-served media paths, ROM paths, byte sizes and hashes
alongside merged text metadata. Existing databases are migrated additively.
Run it after updating ROMM metadata to refresh offline availability. During
execution, missing cached availability is refreshed from the matching ROMM detail
endpoint; unmatched games can be looked up by filename. Lookup previews do not
persist those results.

Matching requires the exact ROM filename and compatible canonical system/media
root. Regional filenames are not collapsed to a parsed title. Duplicate ROMM
matches are rejected unless a nested path disambiguates them. A known ROMM byte
size that differs from the local file is rejected. ROMM performs provider
identification; rom-curator does not hash large files or require per-system
ScreenScraper IDs for this workflow.

ROMM's merged names, descriptions, ratings, genres, developers, publishers and
player counts are used to fill absent XML fields. Existing user-authored fields
remain authoritative. Cached direct-adapter metadata is not an online fallback.

Downloads use ROMM-hosted paths for covers, first screenshots, logos, PDF manuals
and gameplay video files. Upstream credential-bearing URLs are not used or
cached as download offers. YouTube IDs are not downloadable gameplay previews.
Bearer tokens are sent only to the configured ROMM origin; redirects and external
media origins are refused. Use the final ROMM base URL if a reverse proxy would
otherwise redirect requests.

Downloads stream to temporary files, enforce format/size/time checks and publish
without overwriting existing files. Set `romm.max_media_bytes` in rom-curator's
`config.yaml` to raise the default 100 MiB file limit when needed. Invalid files
are reported and left untouched. Retry failed acquisitions on a subsequent run.
Resources retaining a gzip wrapper without an HTTP encoding header are decoded
with limits on both received and decoded bytes before their format is validated.

An offline plan distinguishes unknown cached availability from confirmed absence
in the current ROMM record. When a resource is unavailable there, populate it
through ROMM's metadata scan and retry. The client never silently switches to a
different upstream source or mistakes a remote URL for an existing local file.

## XML, cleanup and exports

Downloaded assets use full ROM stems, retaining region/revision tags, with nested
ROM parent directories mirrored beneath the media folders. The actual response
format determines the extension. Media lookup handles existing plain-stem and
suffix layouts plus valid explicit XML references.

Updates preserve custom tags, attributes, comments, user metadata, folder entries
and games outside the selected system. Shared arcade gamelists are merged by
physical output path and written once by acquisition. Changed XML is saved
atomically with previous contents in `<system>/.curator-backups/`. Malformed XML,
duplicate paths and detected concurrent edits are refused.

Cleanup remains a separate `metadata clean-media` dry run / explicit recycling operation;
full XML ownership and inventory-completeness hardening are still planned.
Flat manuals and full-stem suffix assets are included in metadata exports.
The [export sync workflow](WORKFLOWS.md) supports nested media, filtered destination
gamelists and ES-DE media deployment. Legacy `export build --with-metadata` remains limited
to flat media and copies the NAS XML. Acquiring media updates the NAS library;
device sync is the separate deployment step.

For the optional direct adapter, see [ScreenScraper setup](SCRAPING.md) and pass
`--provider screenscraper` explicitly. No direct-adapter credentials are needed
for the default ROMM path.

## Validation

Run the disposable-fixture regression suite from the repository root:

```bash
python3 -m unittest discover -s tests -q
python3 romcurator.py inventory mappings
python3 romcurator.py device list
```

Tests use isolated ROM trees/databases and mocked provider HTTP; they do not
modify a NAS library or require live credentials. Mapping/profile validation
checks your configured definitions separately from media acquisition.
