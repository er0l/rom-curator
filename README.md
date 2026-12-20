# ROM Curator

Manage a shared ROM library on a NAS and curate selections for multiple devices.
rom-curator indexes your archive, applies device profiles, maintains game media
and gamelists, and transfers selected files to handhelds or other frontends.

The NAS keeps one library. Device profiles select games and translate system
folder names for targets such as Batocera, EmuDeck/Steam Deck and R36S.

## What it does

| Module | Function | Guide |
| --- | --- | --- |
| Inventory | Index ROMs in SQLite, parse filename tags and report on the library | [Inventory and reports](docs/INVENTORY.md) |
| Systems | Map NAS folders to canonical systems and device layouts; check missing mappings | [Systems](docs/SYSTEMS.md) · [NAS layout](docs/NAS_LAYOUT.md) |
| Profiles | Select systems, regions and games for each device | [Device profiles](docs/PROFILES.md) |
| Exports | Generate selection manifests without duplicating ROM data | [Export manifests](docs/EXPORTS.md) |
| Device sync | Transfer manifest selections or apply device curation back to the NAS | [Device transfer](docs/DEVICE_SYNC.md) |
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

Start with one system:

```bash
python3 romcurator.py mappings --check-nas
python3 romcurator.py inventory --systems snes
python3 romcurator.py report --systems snes
python3 romcurator.py profile r36s
python3 romcurator.py explain r36s --systems snes
```

When the selection looks right, generate a manifest and preview a transfer:

```bash
python3 romcurator.py build r36s --systems snes --execute
python3 romcurator.py rom-rsync r36s --dest /run/media/user/SDCARD/roms
```

Add `--execute` to `rom-rsync` after reviewing the transfer. Follow
[getting started](docs/GETTING_STARTED.md) for the full setup sequence, including
optional metadata and media downloads.

## How the pieces fit

1. **Inventory** records the NAS library in a SQLite index.
2. **Optional imports** add ROMM metadata, arcade classification and compatibility data.
3. **Profiles** select games and map them to device folders.
4. **Build/sync** write manifests; **rom-rsync** transfers the selected NAS files.
5. **Media tools** maintain shared assets and XML in the NAS ROM folders.

ROMM is the primary media interface; upstream scraping happens on the ROMM server.
Local media can also be linked without ROMM. ES-DE's filename-based media tree
needs separate device export work; see [current media boundaries](docs/ROMM_MEDIA.md).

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
- [Command reference](docs/COMMANDS.md): every CLI command and its write behavior.
- [Architecture and development](docs/DEVELOPMENT.md): source modules and validation.

The CLI lives in `romcurator.py`, reusable logic in `core/`, and maintenance and
transfer commands in `tools/`. System definitions and target aliases are in
`mappings/`; device selection rules are in `profiles/`.
