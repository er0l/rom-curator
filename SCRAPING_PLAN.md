# Media scraping implementation plan

Status: implementation in progress, based on repository review and provider documentation on 2026-12-20.

Provider decision: ROMM is now the primary interface for metadata and all media,
including manuals and videos. Its server handles upstream providers. Direct
ScreenScraper access remains optional; the provider comparisons below record the
original design exploration.
The initial media audit, ScreenScraper adapter and safe gamelist merge are now
implemented and covered by offline tests. The ROMM adapter is now the default, with authenticated live cover and
screenshot downloads verified. Direct ScreenScraper authentication remains untested. See [current commands and remaining boundaries](docs/ROMM_MEDIA.md).
The architecture and delivery sections below retain the broader target design;
they do not imply that every listed phase has shipped.

Current commands include selection of one inventoried file with `--rom`, offline
and lookup previews, missing-media acquisition, local XML integration with
`gen-gamelist`, and progress output for network-mounted libraries. The disposable
regression suite covers 56 cases. Full orphan-cleanup hardening, nested-media
exports, filtered target gamelists and ES-DE media deployment remain pending.

The [NAS layout reference](docs/NAS_LAYOUT.md) now documents the complete system
catalog and media conventions. `mappings --check-nas` implements the initial
read-only system-boundary check independently of the proposed media audit.

## Intended behavior

For each inventoried game that exists on disk, report its local images, video,
PDF manual and textual metadata; acquire only missing resources; link validated
local files into the appropriate gamelist; and separately offer to recycle media
that no longer belongs to any game. Existing media and user metadata survive
ordinary runs. All mutations require the existing explicit execution flags.

Keep the NAS ROM folders as the durable media library. SQLite records identity,
provenance and scrape progress; rebuilding an index must not require downloading
existing media again. Device exports select from this library.

## Findings before implementation

| Area | Existing implementation | Required work |
| --- | --- | --- |
| Inventory | `core/inventory.py`, `core/scanner.py`, `core/database.py` record paths, parsed titles and file stats, without hashing | Keep inventory local and metadata-only; calculate identification checksums lazily in the scraping workflow |
| Acquisition | `tools/fetch_media.py` downloads cached ROMM cover URLs and first screenshots | Add video/manual provider, shared media detection, streamed validated downloads and persisted progress |
| Media lookup | `tools/gen_gamelist.py` supports suffix and plain-stem layouts, case-insensitively | Extract a shared resolver; recognize manuals, nested paths, explicit XML references and ambiguity |
| Cleanup | `tools/clean_media.py` recognizes manuals and `-manual`, includes co-resident systems, and recycles rather than deletes | Use actual file existence, XML references and shared resolver; distinguish uncertainty from proven orphans |
| Normalization | `tools/normalize_media.py`, `tools/rename_media.py` handle existing layouts | Reuse common naming rules and update associations/references when moving files |
| Gamelists | `tools/gen_gamelist.py` merges selected fields with ROMM/MAME data | Preserve full entries and unknown data; add manuals; repair shared-file writes and malformed-XML handling |
| Export | `core/exporter.py` includes media with `with_metadata`, then `tools/rom_rsync.py` transfers manifest paths | Add manuals and nested assets; generate filtered target gamelists with valid destination paths |

Specific issues observed in the current source:

- `fetch-media` checks only its exact destination `.jpg` path. An existing PNG,
  suffix-style image or XML-referenced image can be missed and downloaded again.
  Downloads write complete response bodies directly to final paths and assume JPG.
- The gamelist SQL join can match multiple ROMM rows for one ROM. Resolve one
  provider association before rendering to avoid duplicate `<game>` entries.
- `generate_gamelist()` creates a new root containing only the selected system.
  The runner writes each system independently even when parent and child systems
  share a gamelist, so later writes can replace sibling entries.
- Malformed existing XML is treated as an empty file. Regeneration can consequently
  overwrite metadata that was not successfully read.
- Only selected fields are actually written back. Custom tags, folder entries,
  attributes, some existing text fields and media at nonstandard paths can be lost.
- Cleanup uses database filename/title membership rather than verifying live ROMs;
  stale rows can retain true orphans, while uninventoried games need protection.
- Export's media folder/suffix lists omit manuals, and it includes the complete
  source gamelist even when only a subset of games/media is exported.
- Configured extension exclusions already cover images, PDF, video and XML.
  New managed media locations must stay excluded even if formats/layouts expand,
  without broadly excluding actual game-data directories.

## Provider choice

Recommend a native provider interface, starting with existing ROMM support plus a
ScreenScraper adapter for missing resources. Do a small authenticated feasibility
spike before committing to the direct adapter.

| Approach | Fit | Tradeoff |
| --- | --- | --- |
| Existing ROMM cache | Reuse current identification, covers, screenshots and text | Current integration does not expose manuals or video; verify deployed ROMM capabilities separately before promising those |
| Direct ScreenScraper API | Documented game images, MP4 videos and PDF manuals; integrated Python CLI and progress handling | Developer credentials/access conditions, user credentials, system ID mapping and account-dependent quotas must be handled |
| Skyscraper backend | Existing provider integrations, resource cache, videos and manuals | External executable, platform mapping, another cache/configuration lifecycle and import/version compatibility |

ScreenScraper requires developers to contact its team for developer credentials;
its API use conditions must fit project distribution. The adapter must respect
returned concurrency and minute/day limits, including failed-lookup limits.
Never hardcode a universal quota. Keep developer/user credentials in environment
variables or private configuration; redact credential-bearing query strings and
download URLs from logs and persisted reports.

If direct API access is unavailable, use Skyscraper through an optional adapter.
Let it scrape/export into an isolated staging area, then import its media and
metadata through the same validation pipeline. Keep rom-curator responsible for
the archive's final gamelist. Verify installed Skyscraper version and explicit
manual/video options. Do not maintain both new backends in the first release.

## Shared model and matching

Proposed modules:

- `core/media.py`: resource types, layout registry, media-root grouping, directory
  index, explicit XML references and ROM-to-media associations.
- `core/scraping.py`: plan creation, cache policy, source selection, job execution
  and reports; no CLI presentation logic.
- `core/scrapers/romm.py`, `core/scrapers/screenscraper.py`: provider adapters with
  lookup, normalized metadata/media offers and quota/error reporting.
- `core/media_download.py`: streamed downloads, limits, validation and atomic
  publication of completed files.
- `tools/media_report.py`, `tools/scrape_media.py`: thin command runners.
- Existing fetch, clean, normalize, gamelist and export commands adopt the resolver
  incrementally; keep their public CLI behavior compatible.

Identify a local game by canonical system and full relative ROM/launcher path,
not parsed title alone. Store provider game identity separately from local variant
identity. Several regional ROMs or discs may share provider metadata, but retain
separate local associations. Use existing launcher/grouping behavior for folder
games and playlists; never independently scrape every supporting track/data file.

Resolution order: validated explicit association or existing XML path; exact
relative ROM path/stem; unambiguous compatible legacy title naming. Preserve
actual filename casing. Legacy title matches with multiple owners must be reported
as ambiguous; do not silently pick a region or sequel. Existing explicitly shared
assets remain protected when any live owner uses them.

Provider matching: explicit user/provider-ID override, cached verified match,
system-scoped checksum match, then conservative filename/title candidates with
region/revision/disc checks. Ambiguous results require a persisted override or
review; no automatic fuzzy match. Cache checksums against size and high-resolution
mtime with explicit invalidation/refresh support. Distinguish archive bytes from
member checksums; do not extract entire archives or hash huge images by default.

Support current suffix-style and plain-stem layouts without renaming existing
files. For new files, default to the established suffix style but use the full ROM
stem, retaining region/revision/disc tags. For nested or colliding ROMs, mirror the
relative ROM parent beneath the media category. The resolver/exporter must support
this before scraping writes such paths. Detect extension-only and case-folding
collisions during planning and require a disambiguated basename/override.

Example new assets for `snes/Chrono Trigger (USA).sfc`:

```text
snes/images/Chrono Trigger (USA)-image.png
snes/screenshots/Chrono Trigger (USA).png
snes/videos/Chrono Trigger (USA)-video.mp4
snes/manuals/Chrono Trigger (USA)-manual.pdf
```

Use actual validated image formats/extensions; this example does not require
conversion to PNG. Choose cover as the default `<image>` role and allow screenshot
or an existing mix image to be preferred explicitly. Artwork compositing and video
transcoding are later features.

Add additive SQLite tables for provider matches, normalized metadata, media
associations and scrape attempts. Record provider ID, match method, language/region,
local resource type/path, fingerprint, status, timestamps and last failure.
Use uniqueness constraints for local identities and resource destinations.
Persist successful progress per item, not only at the end of a system. Re-index
unmanaged existing media without claiming that it was downloaded by a provider.
Expire negative lookups; distinguish unavailable media from transport errors and
unknown availability. Do not persist secrets from provider responses.

## Proposed CLI and execution semantics

These are proposed commands/options, not available functionality:

```bash
# Offline coverage, missing assets, invalid files and broken XML references
python3 romcurator.py media-report --systems snes --types image,video,manual

# Offline plan: consult local media and cached provider information only
python3 romcurator.py scrape-media --systems snes --types image,video,manual

# Optional network lookup preview: consumes API quota, writes no media/XML
python3 romcurator.py scrape-media --systems snes --lookup

# Missing-only acquisition, followed by safe gamelist update by default
python3 romcurator.py scrape-media --systems snes --types image,video,manual --execute

# Separate preview and execution of orphan cleanup
python3 romcurator.py clean-media --systems snes
python3 romcurator.py clean-media --systems snes --execute

# Existing standalone gamelist workflow remains supported
python3 romcurator.py gen-gamelist --systems snes --execute
```

Propose `--provider`, `--limit`, `--language`, `--region`, `--no-gamelist` and
machine-readable report output. Keep refresh of provider metadata separate from
replacement of existing files. Replacement needs an explicit option and preserves
the previous file in the recycle bin. Preview must explain unknown remote
availability rather than promising a download. Document whether lookup previews
write a local cache; default proposal: no persistent changes.

Coverage distinguishes: present and linked; present but unlinked; missing; invalid;
ambiguous; unavailable at provider; not looked up; and failed/retryable.
Show per-resource counts, byte estimates when known, selected source and reasons.
Interrupted runs resume from successful items. A completed second run downloads
nothing and produces no XML diff. Cleanup never runs implicitly during scraping.

Downloads stream to bounded temporary files beside the destination. Check status,
content signature and container/format, reject HTML/error bodies, enforce byte and
time limits, then publish atomically without overwriting an existing destination.
Bound concurrency to provider limits; respect Retry-After and quota exhaustion;
use bounded retries/backoff for transient failures. Protect paths against traversal
and symlink escapes. One failed download must not remove old references or prevent
successful downloads being linked. Record explicit partial-success status.

## Safe gamelist integration and cleanup

Group writes by physical gamelist path. Read once, merge all affected systems,
retain unrelated games and folder entries, then atomically write once after XML
validation and backup. A subset scrape updates only its affected entries. A full
regeneration can rebuild known entries, with stale-entry pruning a separate
explicit operation. Stop on malformed input and leave the original untouched.

Preserve unknown tags, attributes, user names/descriptions, favorites, play counts,
lastplayed, language, region and emulator settings. Default to filling absent
text fields; replacing existing text requires explicit refresh policy. Use a
deterministic configured precedence for new fields (initially ROMM, scraper,
MAME/parsed fallback). Track provenance independently from user overrides.

Add `<manual>` to lookup AND serialization. Emit relative POSIX media paths that
resolve from the final gamelist location. Validate new references against complete
files. Report old broken references rather than silently erasing them; offer
explicit repair. Normalize equivalent ROM path spellings when merging.

Cleanup should evaluate the entire physical media root, including all co-resident
systems, not just selected export/profile games. Before executing, require complete
inventory coverage or a local reconciliation scan; if ROM roots are inaccessible,
scanning is incomplete, or XML cannot be parsed, refuse destructive cleanup for
that root. A missing NAS mount must never look like an empty library.

Protect explicit references belonging to live games/folders and verified shared
associations. Classify remaining files as proven orphan, recognized unlinked asset,
or uncertain/unmanaged file. Only proven orphans are eligible by default. Preserve
system files and directories. Revalidate owners and candidates before moving;
deduplicate shared-root candidates; recycle with collision-safe destinations and
a restore manifest. Keep superseded-format cleanup separately selectable.

Batocera-style gamelists can carry media paths, but frontend behavior varies.
ES-DE explicitly ignores gamelist media tags and uses its own filename-based media
tree. Start with the repository's existing EmulationStation/Batocera convention;
verify R36S/ArkOS manual support on the actual frontend/theme. Add explicit ES-DE
export mapping separately instead of assuming XML alone supports it.

Exports must include manuals, nested assets and only assets associated with
selected games. Generate a target-specific gamelist from the same selected set,
rewrite paths for target layouts, and verify every emitted ROM/media reference is
included. Support profiles containing only a subpath system without requiring
the parent system to be selected. Keep NAS gamelists unchanged by target filtering.

## Delivery order and acceptance checks

1. **Local foundation:** shared layout/resolver and offline `media-report`;
   recognize existing layouts, manuals, XML references and ambiguous ownership.
   Audit is non-mutating and does not contact a provider.
2. **Gamelist correctness:** safe full-entry merge, manual serialization,
   deterministic provider association, grouped writes and atomic backups.
   Verify sibling entries/user fields survive and malformed XML stays untouched.
3. **Acquisition:** migrate ROMM fetching onto the shared planner/downloader;
   complete the ScreenScraper credential/capability spike, then implement one new
   provider. Cache matching/progress and link successful acquisitions by default.
4. **Cleanup and export:** reconcile live ownership, protect shared references,
   add restore manifests, manuals and filtered destination gamelists.
5. **Documentation and pilot:** CLI/config examples and a small console plus
   arcade/multi-disc pilot; confirm frontend display and storage cost before scale.

Use disposable temporary ROM/media trees and isolated SQLite/recycle/export paths.
Introduce focused standard-library tests for data-loss and matching cases, without
requiring live API access. Mock provider responses for tests of quota exhaustion,
timeouts, unavailable manuals, HTML responses, interrupted downloads and resumes.
Cover case differences, multiple regional variants, same stems in different paths,
same stem across extensions, folder games, playlists/discs and shared arcade roots.
Verify an existing PNG prevents a duplicate JPG, second runs are idempotent, subset
writes preserve sibling games, and partial failure never creates a broken new link.
Verify cleanup does not move media for uninventoried/unavailable roots and restores
recycled assets without collisions. Validate export path closure for each target.

Run existing `mappings` and `profiles` validation plus affected command dry runs on
isolated fixtures at implementation time. Live provider smoke testing is an
additional check after credentials are configured; no secrets or real ROM/media
mutations are needed for the offline foundation.

The first release should cover images, one video and one PDF manual per local
game, missing-only behavior, reliable XML updates and explicit orphan recycling.
Defer image mixes, transcoding, multiple manuals/videos, broad fuzzy matching,
additional providers and ES-DE-specific deployment until this flow is reliable.

## Sources and remaining decisions

- [ScreenScraper API v2](https://www.screenscraper.fr/webapi2.php): developer
  access requirements, game lookup, media endpoints and runtime quota fields.
- [Skyscraper scraper modules](https://gemba.github.io/skyscraper/SCRAPINGMODULES/),
  [cache](https://gemba.github.io/skyscraper/CACHE/) and
  [CLI options](https://gemba.github.io/skyscraper/CLIHELP/): optional backend,
  cached resources and explicit manual/video scraping/export.
- [Batocera gamelists](https://github.com/batocera-linux/batocera-emulationstation/blob/master/GAMELISTS.md):
  XML conventions; validate extended fields against actual frontend behavior.
- [ES-DE user guide](https://gitlab.com/es-de/emulationstation-de/-/raw/master/USERGUIDE.md):
  media lookup differs from legacy EmulationStation XML paths.

Before the online-provider phase, settle direct ScreenScraper access versus an
optional Skyscraper dependency, preferred languages/regions, and initial target
frontends. Suggested starting defaults: existing NAS layout, cover as image,
English text/manual preference with documented fallback, missing-only resources,
and existing valid/user-authored content preserved. These choices do not block
the offline audit and gamelist safety work.
