# Frequently asked questions

[Documentation index](README.md) · [Project overview](../README.md)

- [Why does metadata enrich report a duplicate game path?](#why-does-metadata-enrich-report-a-duplicate-game-path)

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
