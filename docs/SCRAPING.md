# Optional direct ScreenScraper adapter

[Documentation index](README.md) · [Project overview](../README.md) · [Media workflow](MEDIA.md)

ROMM is now the default provider. See [the ROMM workflow](ROMM_MEDIA.md) for
normal setup, including manuals and videos without direct developer credentials.
This document describes the optional `--provider screenscraper` adapter.

The first implementation supports an offline local media audit and missing-only
ScreenScraper downloads for images, screenshots, logos, videos and PDF manuals.
Successful downloads are linked into NAS `gamelist.xml` files automatically.
Run inventory first; games absent from the inventory or no longer present on disk
are not scrape candidates. The audit describes live inventoried games, not a full
reconciliation of the filesystem against SQLite.

## Credentials and provider setup

Activate the repository virtual environment after installing `requirements.txt`.
Add these variables to `.env`, alongside the existing ROMM variables:

```dotenv
SCREENSCRAPER_DEV_ID=
SCREENSCRAPER_DEV_PASSWORD=
SCREENSCRAPER_USERNAME=
SCREENSCRAPER_PASSWORD=
```

Developer credentials are required and must be obtained from ScreenScraper for
this application. A personal account is recommended: set both username and
password or leave both empty. Do not reuse another application's developer
credentials. See the [official API access requirements](https://www.screenscraper.fr/webapi2.php).

The loader checks `.env` beside the selected configuration file, then the current
directory. Existing process environment values take precedence. No command-line
password option is provided. `.env` is ignored by Git; `.env.example` contains
only empty placeholders. The implementation does not print credentials or store
credential-bearing media URLs in its cache.

Non-secret preferences belong in `config.yaml` or `config.local.yaml`:

```yaml
screenscraper:
  languages: [en]
  regions: [us, eu, wor, jp]
  delay: 1.0
  max_rom_bytes: 268435456
  max_media_bytes: 104857600
  systems:
    snes: 4
```

The initial configured provider mapping is SNES, verified against
[ScreenScraper system 4](https://www.screenscraper.fr/systemeinfos.php?plateforme=4).
Add other provider numeric system IDs under their ROM Curator canonical names;
NAS folder names and target aliases are separate. An unconfigured system is
reported and is not guessed from its name. Region/language lists are ordered;
unrelated languages or regions are not silently substituted. Regionless media
can be used after configured regional choices.

## Audit and preview

```bash
python3 romcurator.py metadata audit --systems snes
python3 romcurator.py metadata audit --systems snes --details
python3 romcurator.py metadata audit --systems snes --json

# Entirely offline: cached availability when known, otherwise reported as unknown
python3 romcurator.py scrape fetch --provider screenscraper --systems snes --limit 5

# Online lookup preview: consumes quota, writes no cache, media or XML
python3 romcurator.py scrape fetch --provider screenscraper --systems snes --lookup --limit 5
```

Global options such as `--roms`, `--database` and `--config` precede the command.
Media types default to `image,video,manual`; choose from
`image,screenshot,marquee,video,manual` using `--types`.

The audit reports linked, unlinked, missing, invalid and ambiguous media, plus
broken XML references and description coverage in existing XML. An invalid file
has an empty/unrecognized signature or extension; this is a lightweight format
check, not full decoding or proof that the complete media is playable.
Existing valid explicit XML paths are preferred. Both suffix and legacy subfolder
layouts are recognized case-insensitively, preserving actual filename casing.
Case collisions and same-stem/extension collisions are reported as ambiguous.
Title-only fallback is disabled when multiple live games share that parsed title.

## Download and XML integration

```bash
# Small first batch; images, one video and one manual per matched game
python3 romcurator.py scrape fetch --provider screenscraper --systems snes --execute --limit 5

# Include screenshots and logos
python3 romcurator.py scrape fetch --provider screenscraper --systems snes \
  --types image,screenshot,marquee,video,manual --execute

# Download without writing XML; cached text remains available to metadata enrich
python3 romcurator.py scrape fetch --provider screenscraper --systems snes --execute --no-gamelist
python3 romcurator.py metadata enrich --systems snes --offline --execute
```

`--limit` bounds games needing resources, not HTTP requests or downloaded files.
Files above `max_rom_bytes` are skipped before checksumming. Identification uses
the SHA-1 of the file itself and its byte size; the response must confirm both
the selected system and ROM checksum. The scraper does not accept fuzzy matches.
Archive members, folder games and multi-disc launcher grouping need additional
identification support; this first adapter is intended for individual ROM files.
Repacked archives may have no match even if their contents are recognizable.

Downloads use full ROM stems, retaining region/revision tags:

```text
snes/images/Game (USA)-image.png
snes/screenshots/Game (USA).png
snes/images/Game (USA)-marquee.png
snes/videos/Game (USA)-video.mp4
snes/manuals/Game (USA)-manual.pdf
```

Nested ROM parent directories are mirrored beneath each media category. The actual
response signature determines PNG/JPG, MP4/MKV/AVI or PDF extension; no image
conversion, artwork composition or video transcoding is performed.

Existing files are never replaced. Invalid media is reported and left untouched;
inspect it and explicitly recycle/move it before retrying. Downloads stream to
temporary files with byte/time limits, reject HTML/error payloads and publish
without overwriting a destination. Temporary files are removed after ordinary
failures. Symlinks and paths escaping the managed root are refused.

Provider matches and normalized text/media availability are cached in the
inventory's additive `scrape_results` table. Cache entries are tied to file size,
nanosecond modification time, provider system, regions and languages. Raw provider
responses and download URLs are not cached. No-match cache entries expire after
24 hours. `--refresh` bypasses cached matches/misses; it never replaces existing
media. A successful repeat run makes no downloads or semantic XML changes.

The adapter is single-threaded, observes returned minute/day and failed-lookup
limits, and stops on authorization/quota errors. Other network errors are
reported for retry on a later run. It does not perform automatic retry loops.
Successes are retained on partial failures; completed media is linked even when
a later download in the batch hits a quota. Failures return exit status 1;
unavailable provider media or no verified match are reported outcomes, not errors.

XML updates fill missing text fields and preserve existing user names,
descriptions, favorites, ratings, custom tags, attributes, comments, folder entries
and unrelated games. Scraping groups writes by physical gamelist path, including
shared arcade media roots. `metadata enrich` also retains sibling entries and selects
one deterministic ROMM record per local game. Stale entries are not implicitly
pruned. Malformed XML or duplicate game paths abort rather than get overwritten.

Changed XML is written atomically, with prior contents retained in
`<system>/.curator-backups/gamelist-<timestamp>.xml`. A concurrent XML edit detected
before saving is refused. Close the frontend while updating to avoid conflicting
writes. These backups are separate from the recycle bin used by cleanup tools.

## Current boundaries

- `scrape fetch-romm` and default `scrape fetch` now share the authenticated ROMM
  pipeline. This direct adapter is separate and must be selected explicitly.
- Existing `metadata clean-media` still provides separate dry-run/recycling behavior.
  Full XML-reference ownership, inventory-completeness checks and restore-manifest
  hardening remain in the implementation plan. Review its plan before execution,
  especially for custom media names. Scraping never invokes cleanup automatically.
- Legacy `export build --with-metadata` includes flat `manuals/` and `pdfs/`
  assets and full-stem suffix names, with the limits in [Exports](EXPORTS.md).
  Use [`export sync --device PROFILE`](WORKFLOWS.md#update-a-device) for nested
  media, filtered destination XML and ES-DE's separate media/gamelist roots.
  Scraping updates the NAS library; outgoing deployment is a separate step.
- A configured online smoke test still requires valid developer/user credentials.
  Automated tests use disposable ROM/media trees and mocked HTTP only.

See [NAS layout](NAS_LAYOUT.md) and [the full implementation plan](../SCRAPING_PLAN.md).
