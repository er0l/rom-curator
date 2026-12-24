# Import device metadata and media into the NAS

[Documentation index](README.md) · [Device transfer](DEVICE_SYNC.md) · [Everyday workflows](WORKFLOWS.md)

Incoming reconciliation supports **all configured profile systems on a local
mounted card**. It fills missing NAS metadata and media and links local NAS assets
before copying new ones. It preserves the card, existing NAS values and ROMs.
Full bidirectional synchronization remains separate work.

Use `import metadata --device PROFILE`, with `--source` for the incoming ROM
root and `--report` for a new JSON review. The original
`device sync PROFILE --reconcile --dest PATH --reconcile-report NEW_PATH` remains
a compatibility route. Outgoing `export sync` has no reconciliation options.

For simple media-file consolidation without a profile or XML changes, use
[`metadata compare --source PATH --target PATH`](MEDIA.md#compare-and-copy-missing-media).
It copies only missing artwork/videos/manuals with `--execute`; XML generation
can be run separately afterward.

## Preview a system

Run on the machine where the card is mounted and the NAS ROM root is accessible.
The selected canonical systems must be included in the device profile and mapped
to the correct device layout. Both sides need an existing `gamelist.xml`. If the
master has none, first use `metadata enrich --systems SYSTEMS --offline --execute`
to create entries from local ROMs, then preview incoming import before fetching
remaining ROMM gaps.

```bash
./romcurator import metadata --device odroidgosuper --systems amigacd32 \
  --source /run/media/erol/STORAGE/games-internal/roms
```

Select several systems with `--systems amigacd32,snes,gba`. Omit `--systems` to
check all profile systems. In that default scope, absent folders, unmapped device
folders and missing gamelists are skipped and listed under `skipped_systems`.
Explicitly selecting an unavailable system fails with its reason. Malformed XML
and unsafe paths stop planning before any import starts; missing gamelists are
never created implicitly. Generate the NAS gamelist separately if needed.

This mode does not scan/update the inventory database, contact ROMM, copy ROMs,
write device files or infer deletions. It can read a card exposed read-only to the
process. Games associate by a unique exact relative path, then by an exact
relative filename stem. Display titles and regional tags are not used for fuzzy
matching. Every associated game must pass content verification before its text
or media is considered:

- **GBA:** retain the existing uncompressed payload comparison. ZIPs must contain
  exactly one `.gba` member up to 64 MiB. Raw `.gba` and ZIP representations can
  match even when ZIP compression and internal member filenames differ.
- **Other ROM files:** stream SHA-256 over the complete file, with no 64 MiB ROM
  limit. This covers LHA, CHD, ISO, cartridge files and other regular formats.
  Different container encodings, compression, headers or formats are conservatively
  treated as different ROMs, even if they might represent the same game. Generic
  archives are compared as files, not decompressed or checked for internal damage.
- **Disc sets:** CUE, GDI, M3U/M3U8 and CCD entries include their referenced local
  files in the identity. Missing, unparseable, external or escaping references
  are reported as ROM errors. Absolute disc references are refused. This is
  content identity, not a guarantee of emulator compatibility or a health check.
- **Folder-based systems:** when the system mapping has `folder_based: true`, XML
  game paths can name directories. All files, including nested files and hidden
  files, participate in the identity. Descriptor dependencies outside the game
  directory must remain inside the system root and are included too. Scraped or
  personal files stored inside the game directory can therefore make the copies
  differ; they are not silently excluded. Symlinks are refused. Directory entries
  are limited to 100,000 files/components; descriptors to 4 MiB.

Standalone script/shortcut launchers (`.sh`, `.bat`, `.cmd`, `.desktop`, `.lnk`,
`.scummvm`, `.svm`) cannot prove the identity of their external game data. They
are reported for review; a complete game-directory entry can be verified for a
folder-based system. Launchers are never executed.

When several aliases of one system exist, their gamelists are inspected together.
Competing claims on one NAS game stay unmatched. For profile associations and
field exclusions in that case, source paths include the alias relative to the
card ROM root, as shown in the report; with one alias, paths remain relative to
that system folder.

The first hash pass can take time over a network mount. Progress appears periodically while game entries are checked. The preview examines existing live NAS XML entries; it does not
add unlisted NAS ROMs or import unmatched ROMs from the device.

To retain a detailed JSON review, choose a new report path outside both ROM roots:

```bash
./romcurator import metadata --device odroidgosuper --systems amigacd32 \
  --source /run/media/erol/STORAGE/games-internal/roms \
  --report /tmp/amigacd32-review.json
```

Preview writes the local payload hash cache and, if requested, a review report.
Use `--no-hash-cache` to prevent cache reads and writes. Existing report files
are not overwritten. Reports include full metadata candidates, conflicts,
verified associations and content hashes; keep them private if play history is
sensitive.

## See each item as it runs

Add `--verbose` to a reconciliation preview or execution:

```bash
./romcurator import metadata --device odroidgosuper --systems amigacd32 \
  --source /run/media/erol/STORAGE/games-internal/roms --verbose
```

Each game prints a `CHECK` line, its match or skip reason, and field/media actions.
`PLAN FILL`, `PLAN COPY` and `PLAN LINK` describe proposed changes in both modes.
`KEEP`, `SKIP` and `ERROR` explain preserved values or unresolved items. Long
scraped text is kept in the JSON report instead of printed in full.

With `--execute`, `COPYING` and `COPIED` show media publication as it happens.
Copies initially say the XML update is pending. `FILLED` and `LINKED` confirm
actions only after the NAS gamelist is saved successfully; the final `GAMELIST`
line says whether it changed. Failed imports do not print those confirmations.
The usual summary and report remain available. Without `--verbose`, output stays
concise. This flag is specific to incoming metadata import.

Rerunning after a successful import shows the current state: previously imported
items are retained rather than copied again. Use the original execution report
to inspect exactly what that earlier run changed.

## Reviewed filename associations

When verified copies have different filenames, save an explicit association in
the device profile. Settings are keyed by canonical system. With one device alias, paths are relative
to each system folder: the key is the
card ROM and the value is its NAS counterpart.

```yaml
reconciliation:
  associations:
    gba:
      "Classic NES Series - Castlevania (USA, Europe).zip": "Classic NES Series - Castlevania (USA).zip"
```

The normal reconciliation command reads these settings automatically. It still
compares the actual payload hashes and imports only missing NAS fields/media.
NAS filenames, existing nonempty metadata and device files remain unchanged.
Reports identify these matches with `association: profile`. No fuzzy title or
region matching is introduced.

Both sides must retain unique ownership. A target claimed by multiple card
entries is excluded; an active association to a missing or duplicate NAS XML
entry is refused. Paths cannot escape either system directory or traverse
symlinks. Associations whose card entry is absent are listed as
`inactive_associations`, allowing the profile to be used with smaller selections.
The shipped Odroid profile includes the three reviewed Castlevania, Jonny Moseley
and Sonic Genesis associations. Review new variants before adding more.

Matching ROM bytes does not establish that scraped text is factually correct.
To hold suspect fields for one card game, use `reconciliation.skip_fields`:

```yaml
reconciliation:
  skip_fields:
    gba:
      "Jonny Moseley Mad Trix (USA, Europe) (En,Fr,De,Es,It).zip": [developer, publisher]
```

These exclusions apply to incoming text fields only. Source values remain visible
under `skipped_fields` in the report; existing NAS values are preserved. The
Odroid profile holds the card's unverified Panasonic values for that game.
Remove an exclusion only after reviewing or correcting the source metadata.


## Reusing verified payload hashes

Successful ROM payload hashes persist between runs in
`$XDG_CACHE_HOME/rom-curator/payload-hashes.sqlite`, or
`~/.cache/rom-curator/payload-hashes.sqlite` when XDG_CACHE_HOME is unset or not
absolute. The cache belongs to the current machine and user; laptop and NAS runs
normally have separate caches. Preview also populates it, so a subsequent execute
can reuse the hashes. Existing JSON reports are not imported into the cache: the
first run after upgrading still performs a full read.

Reuse requires the same absolute file path, filesystem device ID, inode, size,
modification time and change time, plus the current payload-format version.
Changes or replacements trigger fresh hashing. Only successful, stable reads are
cached; failed reads are retried and reported on later runs. Generic file hashes
use a separate cache version from GBA payload hashes. Directory and descriptor
dependency lists are rebuilt each run; their individual file hashes are reused. Entries commit
as each file is verified, so completed hashes survive an interrupted preview.
The console prints reused and freshly calculated **file** counts, and the review
report includes a `hash_cache` summary. Metadata/media checks still run normally.

To force full payload reads and refresh the cache:

```bash
./romcurator import metadata --device odroidgosuper --systems amigacd32 \
  --source /run/media/erol/STORAGE/games-internal/roms --rehash
```

For a run that does not access the cache, use `--no-hash-cache` instead. Both
options are specific to incoming metadata import and cannot be combined. File stats are a performance
heuristic, not proof that content has not changed. Use `--rehash` when diagnosing
corruption or whenever you need a fresh content comparison. Cache failures produce
a warning and fall back to direct hashing.

An optional `paths.payload_hash_cache` in `config.local.yaml` overrides the cache
location. Keep it local and outside both ROM roots. Relative paths are resolved
against the configuration directory. The cache is disposable and is created
with private file permissions; it does not establish a device synchronization
baseline. Existing checks for concurrent ROM/XML changes still apply before an
import.

## Apply missing NAS values

```bash
./romcurator import metadata --device odroidgosuper --systems amigacd32 \
  --source /run/media/erol/STORAGE/games-internal/roms --execute
```

The workflow recomputes the comparison, then imports only missing approved kinds
of data:

- Text: name, description, developer, publisher, genre, release date, rating and
  players. Existing nonempty values are retained; differences appear in the report.
  Invalid incoming dates/ratings are reported and skipped. Numerically equal
  ratings (such as `0` and `0.00`) and whitespace-only text differences appear
  under `formatting_equivalent`, rather than as conflicts; stored values stay
  unchanged.
- Media: image, thumbnail, marquee, screenshot, video, manual and fanart. Valid
  existing NAS media takes priority, including unlinked full-stem assets. New
  imports use the NAS ROM stem and actual file format; files are never overwritten.
  Individual incoming media files are limited to 256 MiB.
- Favorites, play counts and last-played values are reported but not imported.
  All device files and its XML remain unchanged.

The NAS XML is merged in memory and published atomically with an automatic backup
under `.curator-backups/`. Paths are rewritten to NAS-relative references. Existing
custom fields, missing-ROM entries and unrelated XML are preserved. Concurrent
XML/ROM changes stop the import; source media is hashed again while copying.

A saved execution report is created in `paths.reports` by default. Its `status`
indicates `complete`, `failed`, `preview`, or an interrupted operation marked `applying`.
`counts` describes the proposed actions; a completed report confirms they were
applied, while a failed report must be checked for partial media publication.
Re-running a successful import proposes no duplicate fills or copies.

A single-system report keeps its detailed arrays at the top level. A multi-system
report has `mode: library-bootstrap-import`, a `systems` array containing those
per-system reports, aggregate `counts`, and a `skipped_systems` list. Each system
records its own status, XML changes and published media. All systems are planned
and revalidated before the first write. Execution is sequential and journals each
completed system; a later failure does not roll back earlier successful imports.
GBA-only reports keep their existing mode for the separate GBA review workflow.
Use `--systems gba` when preparing a report for that workflow.

Media is published before XML. If an error happens after some media copies, the
report lists `published_media`; those files may be unlinked until a retry. The
NAS XML backup/expected-original guard protects existing XML. This is not a
cross-filesystem transaction or a complete undo facility.

## What remains for review

Duplicate NAS paths are retained and excluded from association rather than silently
merged. Duplicate device paths, malformed XML and unsafe/symlink paths stop the
inspection. Missing card ROMs and filename/identity mismatches are reported without
any removal decision. Existing NAS media is retained and listed under `retained_media`. Different
sizes are flagged as conflicts; equal-size existing assets are not content-hashed
in this missing-only import. Full media replacement/quality comparison is deferred
to a later delivery. Equal size does not imply identical content.

Unreadable ROMs, unverified dependencies, and damaged GBA payload archives are skipped before any metadata or media is
proposed for that game. The console prints the affected file, and the JSON report
records a `ROM` error with both file paths. Other games continue to be checked.
The archive is left untouched; repair or replace it separately, then rerun the
preview. A completed run can therefore still contain errors requiring review.

Duplicate NAS XML paths can be consolidated with [metadata cleanup-gamelist](MEDIA_MAINTENANCE.md#metadata-cleanup-gamelist), with explicit review of conflicts; importing
unrelated unambiguous games does not remove them. The regular `metadata enrich` command will continue to refuse duplicate
paths until they are resolved.

## Guided menu and next deliveries

Run `./romcurator`, choose **Prepare or update a device**, select the profile and
choose **Import metadata/media from device**, then select systems or leave the
system prompt blank for all present profile systems. The menu previews before its normal explicit
execution confirmation. Outgoing export remains a separate operation.

For missing GBA card ROMs, [device review](DEVICE_REVIEW.md) now supports UUID-bound
individual restores, keep-off decisions and variant acknowledgement. It records
reviewed-item receipts.

Full bidirectional sync still needs complete acknowledged baselines, nonempty
field-conflict choices, ROM additions, preservation of variants during outbound
updates, confirmed NAS recycling and undo. This bootstrap import
creates a provenance report, **not** a successful-sync baseline. Do not infer past
deletions from current NAS/card differences. SSH device sources and separate ES-DE
gamelist/downloaded-media roots are not supported by this incoming mode; it reads
media linked from system-local gamelists. Individual ROM restore/exclusion review
remains GBA-only.
