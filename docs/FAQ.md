# Frequently asked questions

[Documentation index](README.md) · [Project overview](../README.md)

- [Why does metadata enrich report a duplicate game path?](#why-does-metadata-enrich-report-a-duplicate-game-path)
- [How do I remove zero-filled GBA ROMs?](#how-do-i-remove-zero-filled-gba-roms)
- [How do I import missing ROMs after comparing a card?](#how-do-i-import-missing-roms-after-comparing-a-card)
- [Why do matching MAME ZIP names have different sizes?](#why-do-matching-mame-zip-names-have-different-sizes)
- [How do I fix ambiguous path casing during media comparison?](#how-do-i-fix-ambiguous-path-casing-during-media-comparison)
- [Why does ScummVM enrichment report thousands of games?](#why-does-scummvm-enrichment-report-thousands-of-games)

## Why does ScummVM enrichment report thousands of games?

Older versions treated files inside ScummVM game folders as separate games.
Current `metadata enrich`, media audit and ROMM completion select launcher games.
After consolidation they use `.curator-scummvm.json`, including nested hooks;
without a manifest they use top-level `.svm` and `.scummvm` launchers.
Inventory still records the underlying data files
for other library operations, but those files do not count as games in enrichment.

The launcher text is read as a folder reference relative to `scummvm/`. For example,
`queen.svm` containing `Flight of the Amazon Queen` selects that game folder while
the XML launch path remains `./queen.svm`. Media can match the launcher's stem
(`queen`) or its resolved folder name. Some collections put a descriptive label
or an engine ID in the launcher instead; an existing same-stem folder is used as
a fallback. Unresolved folders produce warnings and their launchers remain in
the game list for review. No approximate title matching is performed.

```bash
./romcurator metadata enrich --systems scummvm --offline
./romcurator metadata enrich --systems scummvm --offline --execute
```

Review the preview first. Generation removes non-launcher game entries from the
ScummVM XML, including internal data/archive entries created by older versions.
Existing launcher metadata, custom fields, comments and folder entries are
preserved, and execution backs up the previous XML in `.curator-backups/`.
Malformed, escaping or symlink launcher references stop the operation before XML
is saved. The launcher files and game data are never rewritten.

For metadata imports, compare dedicated `images/`, `videos/` and `manuals/`
directories separately. A whole-tree `metadata compare` also sees image/video
files inside game data directories and may stop on differently cased game folders.
`metadata map-media` supports cartridge payloads, not ScummVM folder associations.

For mixed launcher formats, missing launchers or duplicate folder copies, use
[`metadata consolidate-scummvm`](MEDIA_MAINTENANCE.md#metadata-consolidate-scummvm).
It uses ScummVM detection, compares full file hashes before grouping identical
copies, and saves a reviewable plan before launcher/XML changes. Extensions and
launcher contents depend on the frontend; renaming `.svm` to `.scummvm` alone
does not convert descriptive labels into game IDs or standalone commands.

## Why does metadata enrich report a duplicate game path?

For example, local enrichment may stop with:

```text
ERROR: Duplicate game path in gamelist: ./Adventure Island (USA, Europe).zip
Error: Gamelist generation failed for 1 system(s); existing unreadable XML was preserved
```

This means multiple `<game>` entries in `gamelist.xml` point to the same ROM.
It does not mean you have duplicate ROM files. Entries can contain identical,
complementary or conflicting metadata. Enrichment preserves the existing XML
and stops rather than silently discard one of those entries.

Use `metadata cleanup-gamelist` to consolidate the XML before rerunning enrichment.
For automatic cleanup without creating a resolutions file, preview with
`--conflicts first`:

```bash
./romcurator metadata cleanup-gamelist \
  --gamelist /mnt/storage/roms/gb/gamelist.xml \
  --conflicts first --review /tmp/gb-duplicates-auto-preview.json
```

The policy keeps the first non-empty value for each field in XML entry order
and fills missing fields from other entries. It merges all duplicate groups,
including those with conflicts, without requiring a separate
`gb-duplicates-resolutions.json`. It does not verify which conflicting game facts
are correct: descriptions, dates, ratings and personal play data follow the same
rule. Use `--conflicts last` if you want the last non-empty value instead.

The optional `--review` report records all original entries and conflict choices.
It must be a new file; use another filename or omit the option on subsequent runs.
Preview does not change the gamelist.

Apply the policy, then regenerate local media links:

```bash
./romcurator metadata cleanup-gamelist \
  --gamelist /mnt/storage/roms/gb/gamelist.xml \
  --conflicts first --execute

./romcurator metadata enrich --systems gb --offline --execute
```

Replace `gb` and the gamelist path with your system. Cleanup backs up the XML
under that system's `.curator-backups/` directory, retains the first entry's
position and ROM path spelling, and does not change ROMs or media files.
Offline enrichment refreshes inventory and links local media without contacting
ROMM.

Without `--conflicts first` or `--conflicts last`, cleanup defaults to
`--conflicts review`: unresolved duplicate groups remain intact, so enrichment
can still fail afterward. For individual field choices, use `--resolutions` as
described in the [cleanup command reference](MEDIA_MAINTENANCE.md#metadata-cleanup-gamelist).

## How do I remove zero-filled GBA ROMs?

A ROM archive can open successfully yet contain a payload made entirely of zero
bytes. Use the dedicated GBA cleanup command to verify the payload before removal:

```bash
./romcurator roms clean-zero --systems gba
./romcurator roms clean-zero --systems gba --execute
```

Preview changes nothing. Execution copies verified candidates to the configured
recycle bin and checks the backup before removing the library copy. Media and
XML entries remain untouched. If an earlier `import roms` audit already found the
zero-filled files, add `--from-report /tmp/gba-rom-plan.json` to recheck only those
candidates. No source card or replacement ROM is required. This currently
supports GBA only; it does not delete arbitrary corrupt or unsupported archives.
See [zero-filled cleanup](ARCHIVE_MAINTENANCE.md#roms-clean-zero) for limits and recovery.

## How do I import missing ROMs after comparing a card?

By default `import compare` checks filenames and sizes only and has no `--execute` option.
Different ZIP sizes can contain identical ROMs, while differently named ROMs can
also be identical. For verified cartridge imports, use `import roms`:

```bash
./romcurator import roms \
  --source /run/media/erol/STORAGE/games-internal/roms \
  --target /mnt/storage/roms --systems gbc \
  --report /tmp/gbc-rom-plan.json

./romcurator import roms --plan /tmp/gbc-rom-plan.json --add-missing --execute
```

Pass the parent ROM roots, containing `gbc/`, rather than the GBC directories
themselves. Use a new report path. The preview hashes raw cartridges or ZIP
payloads and reports identical games, proposed additions, recoverable zero-filled
copies and items left for review. Execution revalidates the saved plan and refuses
to overwrite an existing file. Use another supported canonical system in place
of `gbc`; each plan covers one system. These imports leave XML and media unchanged.
See [cartridge import](IMPORT.md#cartridge-rom-consolidation) for supported systems,
size limits, recovery flags and the metadata steps afterward.

## Why do matching MAME ZIP names have different sizes?

ZIP compression, comments or different member contents can change archive size.
A size mismatch does not establish that your NAS copy is incorrect. If the NAS
has already been validated against the correct MAME XML/DAT, keep it as master.

Verify just the same-name, different-size archives:

```bash
./romcurator import compare \
  --source /run/media/erol/STORAGE/games-internal/roms/mame \
  --target /mnt/storage/roms/mame2003-plus \
  --ext zip --verify-size-mismatches \
  --report /tmp/mame-zip-differences.json
```

This reads and hashes every file inside the selected ZIPs, then reports identical
contents, extra members, changed members or verification errors. There is no
`--execute` step: neither library changes. Same-size and unmatched archives stay
unverified. Different contents do not establish which romset is correct for your
emulator; use the expected core's XML/DAT for that. See [folder comparison](ARCHIVE_MAINTENANCE.md#compare-folders).
Our existing `roms check-dat` matches archive names to the XML/DAT, rather than
validating member checksums, and `metadata import-arcade` only imports metadata.
Neither operation alone establishes that every ROM inside a ZIP is correct.

## How do I fix ambiguous path casing during media comparison?

Two NAS files can differ only in capitalization yet contain different artwork.
`metadata compare` refuses this ambiguity. Preview consolidation for the affected
system:

```bash
./romcurator metadata consolidate-case --target /mnt/storage/roms/megadrive
./romcurator metadata consolidate-case --target /mnt/storage/roms/megadrive --execute
```

The referenced filename is kept, while unreferenced variants receive distinct
`-case-alt-N` names. All media bytes and existing XML links are preserved. Execution
saves a journal under the system's `.curator-backups/`. Multiple referenced variants,
directory conflicts and non-media conflicts remain blocked for review.

Rerun `metadata compare` afterward, then use its `--execute` flag to copy missing
media. See [case consolidation](MEDIA_MAINTENANCE.md#metadata-consolidate-case) for
reports, failure handling and cleanup precautions.
