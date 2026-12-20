# Getting started

[Documentation index](README.md) · [Project overview](../README.md)

Set up rom-curator, index a small part of the library and preview your first device selection.

- [Install](#install)
- [Set library paths](#set-library-paths)
- [Inventory and inspect](#inventory-and-inspect)
- [Preview and transfer](#preview-and-transfer)
- [Add descriptions and media](#add-descriptions-and-media)

## Install

Use Python 3.11 or newer, from the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 romcurator.py --help
```

## Set library paths

Create `config.local.yaml` with your `paths` overrides using the
[configuration guide](CONFIGURATION.md). Keep the shared NAS layout independent
of device-specific aliases. Compare your folders with the [NAS layout](NAS_LAYOUT.md):

```bash
python3 romcurator.py mappings --check-nas
python3 romcurator.py profiles
```

## Inventory and inspect

Start with a single system so path and mapping mistakes are easy to see:

```bash
python3 romcurator.py inventory --systems snes
python3 romcurator.py report
```

Inventory updates SQLite metadata; it does not rename or move ROMs. Rerun it after
changing ROM files. See [inventory and reports](INVENTORY.md) for incremental scans.

## Preview and transfer

Pick or edit a [device profile](PROFILES.md), then:

```bash
python3 romcurator.py explain r36s --systems snes
python3 romcurator.py build r36s --systems snes --execute
python3 romcurator.py rom-rsync r36s --dest /run/media/user/SDCARD/roms
```

The build writes an [export manifest](EXPORTS.md). The final command previews a
[device transfer](DEVICE_SYNC.md); add `--execute` after reviewing it.

## Add descriptions and media

ROMM is optional for basic inventory and exports. If you use it, configure `.env`
as described in [ROMM sync](ROMM_SYNC.md), then:

```bash
python3 romcurator.py romm-sync
python3 romcurator.py media-report --systems snes --details
python3 romcurator.py scrape-media --systems snes --lookup
python3 romcurator.py scrape-media --systems snes --execute
python3 romcurator.py gen-gamelist --systems snes --execute
```

`gen-gamelist` can also link existing local media without ROMM. Continue with the
[media workflow](MEDIA.md) for single-ROM tests, status meanings and frontend limits.
