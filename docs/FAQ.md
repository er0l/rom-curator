# Frequently asked questions

[Documentation index](README.md) · [Project overview](../README.md)

- [Why does metadata enrich report a duplicate game path?](#why-does-metadata-enrich-report-a-duplicate-game-path)
- [How do I remove zero-filled GBA ROMs?](#how-do-i-remove-zero-filled-gba-roms)
- [How do I import missing ROMs after comparing a card?](#how-do-i-import-missing-roms-after-comparing-a-card)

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

`import compare` checks filenames and sizes only and has no `--execute` option.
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
