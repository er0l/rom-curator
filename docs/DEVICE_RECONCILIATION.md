# Import device metadata and media into the NAS

[Documentation index](README.md) · [Device transfer](DEVICE_SYNC.md) · [Everyday workflows](WORKFLOWS.md)

The first reconciliation delivery supports **GBA bootstrap imports from a local
mounted card**. It fills missing NAS metadata and media while preserving the
card. It does not implement the full bidirectional workflow yet.

## Preview GBA

Run on the machine where the card is mounted and the NAS ROM root is accessible.
The profile must include canonical `gba` and select the correct device layout.

```bash
./romcurator device sync odroidgosuper --systems gba \
  --dest /run/media/erol/STORAGE/games-internal/roms --reconcile
```

This mode does not scan/update the inventory database, contact ROMM, copy ROMs,
write device files or infer deletions. It can read a card exposed read-only to the
process. Each matched ROM's uncompressed GBA payload is SHA-256 compared on both
sides, using cached digests for unchanged files when available. ZIP compression and internal member filenames may differ; the archive must
contain exactly one `.gba` member, up to 64 MiB. Raw `.gba` and ZIP representations
can match by an otherwise exact relative filename stem. Parsed display titles
and regional tags are not used for fuzzy association.

The first hash pass can take time over a network mount. Progress appears periodically while game entries are checked. The preview examines existing live NAS XML entries; it does not
add unlisted NAS ROMs or import unmatched ROMs from the device.

To retain a detailed JSON review, choose a new report path outside both ROM roots:

```bash
./romcurator device sync odroidgosuper --systems gba \
  --dest /run/media/erol/STORAGE/games-internal/roms --reconcile \
  --reconcile-report /tmp/gba-review.json
```

Preview writes the local payload hash cache and, if requested, a review report.
Use `--no-hash-cache` to prevent cache reads and writes. Existing report files
are not overwritten. Reports include full metadata candidates, conflicts,
verified associations and content hashes; keep them private if play history is
sensitive.

## Reviewed filename associations

When verified copies have different filenames, save an explicit association in
the device profile. Paths are relative to each system folder: the key is the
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
cached; damaged archives are retried and reported on later runs. Entries commit
as each file is verified, so completed hashes survive an interrupted preview.
The console prints reused and freshly calculated **file** counts, and the review
report includes a `hash_cache` summary. Metadata/media checks still run normally.

To force full payload reads and refresh the cache:

```bash
./romcurator device sync odroidgosuper --systems gba \
  --dest /run/media/erol/STORAGE/games-internal/roms --reconcile --rehash
```

For a run that does not access the cache, use `--no-hash-cache` instead. Both
options require `--reconcile` and cannot be combined. File stats are a performance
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
./romcurator device sync odroidgosuper --systems gba \
  --dest /run/media/erol/STORAGE/games-internal/roms --reconcile --execute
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
indicates `complete`, `failed` or an interrupted operation still marked `preview`.
`counts` describes the proposed actions; a completed report confirms they were
applied, while a failed report must be checked for partial media publication.
Re-running a successful import proposes no duplicate fills or copies.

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

Unreadable or damaged ROM archives are skipped before any metadata or media is
proposed for that game. The console prints the affected file, and the JSON report
records a `ROM` error with both file paths. Other games continue to be checked.
The archive is left untouched; repair or replace it separately, then rerun the
preview. A completed run can therefore still contain errors requiring review.

Duplicate NAS XML paths can be consolidated with [cleanup-gamelist](MEDIA_MAINTENANCE.md#cleanup-gamelist), with explicit review of conflicts; importing
unrelated unambiguous games does not remove them. The regular `gen-gamelist` command will continue to refuse duplicate
paths until they are resolved.

## Guided menu and next deliveries

Run `./romcurator`, choose **Prepare or update a device**, select the profile and
choose **Import GBA metadata/media**. The menu previews before its normal explicit
execution confirmation. Outgoing export remains a separate operation.

For missing card ROMs, [device review](DEVICE_REVIEW.md) now supports UUID-bound
individual restores, keep-off decisions and variant acknowledgement. It records
reviewed-item receipts.

Full bidirectional sync still needs complete acknowledged baselines, nonempty
field-conflict choices, ROM additions, preservation of variants during outbound
updates, confirmed NAS recycling and undo. This bootstrap import
creates a provenance report, **not** a successful-sync baseline. Do not infer past
deletions from current NAS/card differences. Other systems and SSH device sources
are not supported by this first delivery.
