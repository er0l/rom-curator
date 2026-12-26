# ROM Curator

Manage a shared ROM library on a NAS and curate selections for multiple devices.
rom-curator indexes your archive, applies device profiles, maintains game media
and gamelists, and transfers selected files to handhelds or other frontends.

The NAS keeps one library. Device profiles select games and translate system
folder names for targets such as Batocera, UnofficialOS, EmuDeck/Steam Deck and R36S.

For everyday use, open the guided menu with `./romcurator` after activating the
virtual environment, or use the [functional commands](docs/CLI.md): `inventory`,
`import`, `export`, `metadata`, `device`, `scrape` and `roms`. Each group shows
help when typed alone; `GROUP ACTION --help` lists supported parameters. Startup
shows a read-only inventory overview and readiness status before the menu.

## What it does

| Module | Function | Guide |
| --- | --- | --- |
| Inventory | Master SQLite catalog, reports, hashes, system discovery and folder mapping checks | [Inventory](docs/INVENTORY.md) |
| Systems | Map NAS folders to canonical systems and device layouts; check missing mappings | [Systems](docs/INVENTORY.md#mapping-model) · [NAS layout](docs/NAS_LAYOUT.md) |
| Profiles | Select systems, regions and games for each device | [Device profiles](docs/PROFILES.md) |
| Exports | Generate selection manifests without duplicating ROM data | [Export manifests](docs/EXPORTS.md) |
| Device sync | Export selections, import missing metadata/media from devices, or review device curation | [Device transfer](docs/DEVICE_SYNC.md) · [Incoming import](docs/DEVICE_RECONCILIATION.md) · [Card review](docs/DEVICE_REVIEW.md) |
| ROMM | Cache descriptions, ratings and identification data | [ROMM sync](docs/ROMM_SYNC.md) |
| Media | Audit/download images, videos and manuals; integrate media into `gamelist.xml` | [Media workflow](docs/MEDIA.md) |
| Maintenance | Compress/check archives, deduplicate titles, normalize media and create playlists | [Archive tools](docs/ARCHIVE_MAINTENANCE.md) · [Media tools](docs/MEDIA_MAINTENANCE.md) |
| Curation | Review low-rated games, arcade romsets and hardware compatibility | [Curation](docs/CURATION.md) · [Arcade](docs/ARCADE.md) · [Compatibility](docs/COMPATIBILITY.md) |

## Quick start

Use Python 3.11 or newer and run commands from the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 romcurator.py --help
```

Set NAS and output paths in `config.local.yaml`, using [config.yaml](config.yaml)
as the reference. See [configuration](docs/CONFIGURATION.md) for overrides and
optional `.env` credentials.

Open the guided menu:

```bash
./romcurator
```

Build and maintain the master catalog using the [Inventory guide](docs/INVENTORY.md).
Start by checking folder mappings, recording the library and inspecting saved totals:

```bash
./romcurator inventory check
./romcurator inventory scan
./romcurator inventory status
```

Later, use `inventory update`, optionally scoped with `--systems gba,snes`.
Inventory scan/update write SQLite immediately; they do not change ROMs or XML.
The guide covers reports, hashes and interpretation of folder-mapping checks.

To consolidate device metadata and export a selection, start with previews:

```bash
./romcurator import metadata --device odroidgosuper --systems gba --source /media/card/roms
./romcurator metadata enrich --systems gba
./romcurator export plan --device odroidgosuper --systems gba
./romcurator export sync --device odroidgosuper --systems gba --dest /media/card/roms
```

For a direct media-folder comparison without a profile, use
`metadata compare --source /media/card/roms/gba --target /mnt/storage/roms/gba --detail`.
Add `--execute` to copy missing artwork, videos and manuals while keeping existing
target files and gamelists. Generate XML links separately afterward. See
[media consolidation](docs/MEDIA.md#compare-and-copy-missing-media).

If card and NAS ROM names differ, run `metadata map-media --system gb --source
/media/card/roms/gb --target /mnt/storage/roms/gb` before cleaning orphan candidates.
It verifies raw/ZIP cartridge payloads and proposes media copies under the NAS
ROM names. See [media rescue](docs/MEDIA.md#map-differently-named-media-before-cleanup).

For mixed ScummVM launchers and folder copies, use
[`metadata consolidate-scummvm`](docs/MEDIA_MAINTENANCE.md#metadata-consolidate-scummvm).
It detects games with ScummVM and saves a plan before creating canonical launchers,
transferring XML links and backing up retired launchers. Game data is retained.

Incoming metadata import fills gaps for matching ROMs. [Cartridge ROM import](docs/IMPORT.md)
plans missing-payload additions and zero-filled master recovery for GBC, GB, GBA,
Game Gear, NES, SNES and other mapped cartridge systems, one system per plan.
Disc/folder-based imports and general overwrite decisions remain future work. See the
[consolidation workflow and current limits](docs/CLI.md).

These actions preview by default; add `--execute` after reviewing each preview.
`import metadata` needs existing gamelists on both sides; use
`metadata enrich --systems gba --offline --execute` first if the master XML is
missing. `export sync` refreshes inventory, selects games, prepares frontend
files and transfers in order. It does not need a separate manifest build.

If enrichment stops with `Duplicate game path in gamelist`, see the
[FAQ cleanup workflow](docs/FAQ.md#why-does-metadata-enrich-report-a-duplicate-game-path)
to merge repeated XML entries automatically before rerunning enrichment.

To find unusable all-zero GBA ROMs, preview `roms clean-zero --systems gba`.
Add `--execute` to move freshly verified candidates to the configured recycle bin.
See [zero-filled ROM cleanup](docs/ARCHIVE_MAINTENANCE.md#roms-clean-zero).

Global path options go before the group; action options go after the action:

```bash
./romcurator --database /tmp/curator.sqlite inventory update --systems gba
./romcurator export sync --device odroidgosuper --help
```

Grouped profile actions use `--device PROFILE`. Most system filters use
`--systems snes,gba`; `roms zip`, `roms dedup` and `metadata arcade-report` use
singular `--system`. See the [command reference](docs/COMMANDS.md) for exceptions.

The guided menu and existing task workflows are also available:

```bash
./romcurator status
./romcurator library refresh snes
./romcurator media complete snes
./romcurator export sync --device r36s --dest /run/media/user/SDCARD/roms
```

The three task workflows preview by default. `library refresh` and `media complete`
take positional system lists; the equivalent outgoing grouped route is
`export sync --device PROFILE`. The menu asks for confirmation. Preview scans use
a disposable inventory copy and do not change the saved library or device. `python3 romcurator.py` is an
equivalent entry point. See [getting started](docs/GETTING_STARTED.md) for setup.

## How the pieces fit

1. **Inventory** records the NAS library in a SQLite index.
2. **Optional imports** add ROMM metadata, arcade classification and compatibility data.
3. **Metadata enrich** reuses local assets, fetches missing ROMM media and updates XML.
4. **Export sync** refreshes inventory, applies the profile, generates filtered
   frontend files and transfers ROMs and media without deleting destination files.

ROMM is the primary media interface; upstream scraping happens on the ROMM server.
Local media can also be linked without ROMM. Device sync supports EmulationStation
and ES-DE; ES-DE requires explicit media and gamelist destinations configured once
in its profile. See [device setup](docs/WORKFLOWS.md#device-setup).

Individual tools remain available for advanced use: `./romcurator --advanced-help`.

## Working safely

Inventory updates metadata without changing ROM files. Export builds write
manifests, so they do not copy or hardlink the archive. Maintenance and transfer
commands preview changes by default and require `--execute` to apply them.
Imports, reports and profile edits have their own write behavior, documented in
the [command reference](docs/COMMANDS.md).

Archive removals use the configured recycle bin. Device-side `export transfer --delete`
is a separate opt-in deletion and does not use that bin. Keep private overrides
in `config.local.yaml` and credentials in `.env`; never commit secrets.

## Documentation and development

- [Documentation index](docs/README.md): choose a guide by task.
- [Everyday workflows](docs/WORKFLOWS.md): menu, previews, media and device setup.
- [Feature map](docs/FEATURE_MAP.md): every original tool, its workflow and remaining guided-interface gaps.
- [Command reference](docs/COMMANDS.md): every CLI command and its write behavior.
- [Architecture and development](docs/DEVELOPMENT.md): source modules and validation.

The CLI lives in `romcurator.py`, reusable logic in `core/`, and maintenance and
transfer commands in `tools/`. System definitions and target aliases are in
`mappings/`; device selection rules are in `profiles/`.
