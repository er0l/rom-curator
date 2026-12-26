# Import into the master library

[Documentation index](README.md) · [Functional commands](CLI.md)

The master stays the source of truth. Incoming devices supply ROMs and scraped
metadata; importing never changes the device. Use `./romcurator import` for help.

| Action | Purpose |
| --- | --- |
| `import roms` | Audit cartridge payloads, save a consolidation plan and apply selected ROM additions or zero-filled master recovery |
| `import metadata` | Fill missing master metadata/media for verified matching games; see [reconciliation](DEVICE_RECONCILIATION.md) |
| `import compare` | Quick filename/size comparison; optional `--verify-size-mismatches` hashes multi-file ZIP contents for same-name size mismatches |
| `import review-deletions` | Legacy manifest-based interactive deletion review; see [device curation](DEVICE_SYNC.md) |

<a id="gba-rom-consolidation"></a>

## Cartridge ROM consolidation

Run on the laptop when the SD card is mounted there. `--source` and `--target`
are **ROM roots containing the system folder**, not the system folders themselves. The configured
master is used when `--target` is omitted. No device profile or gamelist is needed.
Use **one canonical system per plan** with `--systems`, such as `gbc`, `gb`, `gba`,
`gamegear`, `nes` or `snes`. Comma-separated scopes are not accepted by this action.
The configured mapping's `nas` folder name is used under both roots; for example,
`--systems gbc` reads `SOURCE/gbc/` and `TARGET/gbc/`.

```bash
./romcurator import roms \
  --source /run/media/erol/STORAGE/games-internal/roms \
  --target /mnt/storage/roms --systems gbc \
  --report /tmp/gbc-rom-plan.json
```

This enumerates both folders, including ROMs absent from gamelists. It reads raw
cartridge files with extensions declared for the selected system, or the single
supported cartridge payload inside ZIPs, and compares SHA-256 hashes.
ZIP compression, internal payload filenames and outer filenames do not determine
payload equality. Hidden, media and personal-data directories are excluded;
`.7z`, `.rar` and `.gz` archives are reported as unsupported, never imported.
Symlink ROMs are flagged; symlink directories stop the audit for review.

Systems must have declared raw `extensions` and must not be folder-based.
The shipped mappings currently support Atari 2600/5200/7800, Famicom/FDS/NES,
Game Gear, GB/GBA/GBC/SGB, Lynx, Master System, Mega Drive, N64, NDS, Neo Geo
Pocket/Color, PC Engine, Pokémon Mini, Sega 32X, SNES, Supervision, Virtual Boy
and WonderSwan/Color. Use canonical keys from [system mappings](../mappings/systems.yaml),
such as `pcengine`, `ngpc` or `wonderswancolor`.

Payloads are bounded to **64 MiB**, including NDS; larger cartridges remain for
review. ZIPs may contain directory entries but must have exactly one file, with
a supported cartridge extension. Multi-file archives, disc images and folder-based
games are outside this workflow. Headers, padding and byte order are not normalized:
different raw representations remain different payloads. Hashes verify equality,
not authenticity. Legacy GBA import plans are still accepted; new plans record
the canonical system and extension rules, which are checked against current mappings.

Preview writes only the local payload hash cache and the requested plan. Use a
new report path each time. Existing verified hashes are reused when file
fingerprints match. `--rehash` forces fresh reads, useful when diagnosing
corruption; `--no-hash-cache` bypasses the cache. These two flags cannot be combined.
The cache follows the [existing payload cache rules](DEVICE_RECONCILIATION.md#reusing-verified-payload-hashes).

The console gives a short summary:

| Finding | Behavior |
| --- | --- |
| Identical payload, including different filenames/compression | No ROM copy needed |
| New readable payload with no conflicting path/stem | Propose adding it under its incoming relative path |
| One corresponding master ROM has an entirely zero-filled payload | Propose replacing it with the readable nonzero incoming copy; recycle the original first |
| Duplicate incoming payload already proposed for import | Avoid an additional duplicate copy |
| Different nonzero payloads, unreadable master or ambiguous association | Leave both unchanged for review |
| Unreadable, zero-filled or unsupported incoming file | Leave unchanged for review |

The complete plan retains each observation and SHA-256, but you do not need to
review identical files or individual metadata fields. Show the summary again:

```bash
./romcurator import roms --plan /tmp/gbc-rom-plan.json
```

Readability and a nonzero payload do not establish an authentic or correct dump.
A damaged archive with plausible nonzero data remains a separate validation task.
The master issue count also covers NAS-only files without a device counterpart.

## Apply selected actions

After checking the short summary, select the categories to apply:

```bash
./romcurator import roms --plan /tmp/gbc-rom-plan.json \
  --add-missing --recover-zero-filled --execute
```

Use just `--add-missing` or just `--recover-zero-filled` to apply one category.
No other differences are overwritten. Metadata and gamelists remain unchanged.

Execution re-audits the folders and rejects a stale or edited plan. It stages all
selected incoming files and freshly verifies their payload hashes before changing
master ROMs. New-file publication refuses an existing destination. Recovery
freshly verifies the old zero-filled payload, copies and verifies its original
archive in the configured recycle bin under `rom-import-TIMESTAMP/SYSTEM/`, then
replaces that master file. Recovery preserves the master's raw/ZIP representation,
repackaging the incoming payload when necessary. Enough space is needed for staging and recycle copies.
An execution journal is saved beside the plan, or at a new `--result PATH`.
Keep it and the recycle copies until the result is checked. Do not run other ROM
writers during execution.

If execution fails partway, completed actions remain applied and the journal
records progress; there is no automatic rollback. Generate a new preview before
retrying. Successfully imported payloads will now appear as identical.

## Continue with metadata

Refresh only the affected catalog, then preview metadata/media reconciliation:

```bash
./romcurator inventory update --systems gbc
./romcurator import metadata --device odroidgosuper --systems gbc \
  --source /run/media/erol/STORAGE/games-internal/roms \
  --report /tmp/gbc-metadata-preview.json
```

Use a new report filename and `--execute` to import missing metadata/media.
Then `metadata enrich --systems gbc` previews local linking and remaining ROMM
gaps; add `--execute` to apply. Full two-way deletion inference, disc/folder-based
ROM import, and automatic decisions between different nonzero ROMs remain outside
this action.
