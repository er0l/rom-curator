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
of device-specific aliases. Follow [Inventory: check folder mappings](INVENTORY.md#check-folder-mappings)
to validate the master, and consult [NAS layout](NAS_LAYOUT.md) for the folder tree.

## Inventory and inspect

Build and inspect the master catalog using [Inventory](INVENTORY.md).
Start with a single system so path and mapping mistakes are easy to see.
The existing library workflow can additionally refresh the ROMM cache:

```bash
./romcurator status
./romcurator library refresh snes
./romcurator library refresh snes --execute
```

The workflow updates SQLite metadata and configured ROMM cache; it does not rename
or move ROMs. Preview is the default. For a guided version of these tasks, run
`./romcurator` without arguments.

## Preview and transfer

Pick or edit a [device profile](PROFILES.md), then:

```bash
./romcurator device sync r36s --systems snes --dest /run/media/user/SDCARD/roms
./romcurator device sync r36s --systems snes --dest /run/media/user/SDCARD/roms --execute
```

Device sync handles inventory, selection, frontend preparation and transfer in
order. Review the first command's preview before executing the second. Save the
destination in the profile to omit it next time. [ES-DE setup](WORKFLOWS.md#device-setup)
also needs media and gamelist roots.

## Add descriptions and media

ROMM is optional for basic inventory and exports. If you use it, configure `.env`
as described in [ROMM sync](ROMM_SYNC.md), then:

```bash
./romcurator media complete snes
./romcurator media complete snes --execute
```

The workflow handles inventory, downloads, local media links and XML. Without ROMM
credentials it links existing local media and cached descriptions. Continue with
[everyday workflows](WORKFLOWS.md) for single-ROM tests, status meanings and recovery.
All [individual tools](COMMANDS.md) remain available through `--advanced-help`.
