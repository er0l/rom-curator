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
| Inventory | Build/update the master SQLite catalog: ROMs, bundles, XML metadata, media references and hashes | [Master catalog](docs/MASTER_CATALOG.md) · [Legacy reports](docs/INVENTORY.md) |
| Systems | Map NAS folders to canonical systems and device layouts; check missing mappings | [Systems](docs/SYSTEMS.md) · [NAS layout](docs/NAS_LAYOUT.md) |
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

Build the master catalog without changing ROMs or gamelists:

```bash
./romcurator inventory check
./romcurator inventory scan
./romcurator inventory status
```

Use `inventory update` for later refreshes. Hashing is separate with `inventory verify`.
Run `inventory` for usage, or `inventory status --help` for action parameters.
MAME classification is available as `metadata import-arcade`.

To consolidate device metadata and export a selection, start with previews:

```bash
./romcurator import metadata --device odroidgosuper --systems gba --source /media/card/roms
./romcurator metadata enrich --systems gba
./romcurator export sync --device odroidgosuper --systems gba --dest /media/card/roms
```

Incoming metadata import fills gaps for matching ROMs; importing unmatched ROM
files and resolving overwrite decisions remain future work. See the
[consolidation workflow and current limits](docs/CLI.md).

Or use the existing task workflows directly. They handle the required command order:

```bash
./romcurator status
./romcurator library refresh snes
./romcurator media complete snes
./romcurator device sync r36s --dest /run/media/user/SDCARD/roms
```

The three task workflows preview by default; add `--execute` after reviewing the
output. The menu asks for confirmation. Preview scans use a disposable inventory
copy and do not change the saved library or device. `python3 romcurator.py` is an
equivalent entry point. See [getting started](docs/GETTING_STARTED.md) for setup.

## How the pieces fit

1. **Inventory** records the NAS library in a SQLite index.
2. **Optional imports** add ROMM metadata, arcade classification and compatibility data.
3. **Media complete** reuses local assets, fetches missing ROMM media and updates XML.
4. **Device sync** refreshes inventory, applies the profile, generates filtered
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

Archive removals use the configured recycle bin. Device-side `rom-rsync --delete`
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
