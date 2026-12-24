# Getting started

[Documentation index](README.md) · [Project overview](../README.md)

Set up rom-curator, index a small part of the library and preview your first device selection.

- [Install](#install)
- [Set library paths](#set-library-paths)
- [Inventory and inspect](#inventory-and-inspect)
- [Add descriptions and media](#add-descriptions-and-media)
- [Preview and transfer](#preview-and-transfer)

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

```bash
./romcurator status
./romcurator inventory check
./romcurator inventory scan --systems snes
./romcurator inventory status --systems snes
```

Scan writes SQLite immediately, without changing ROMs or XML. Later use
`inventory update --systems snes`. Optional `metadata refresh` refreshes the whole
ROMM cache immediately. For a guided version, run `./romcurator` without arguments;
the existing `library refresh snes` workflow previews inventory/cache updates
and applies them with `--execute`.

## Add descriptions and media

ROMM is optional for basic inventory and exports. If you use it, configure `.env`
as described in [ROMM sync](ROMM_SYNC.md), then:

```bash
./romcurator metadata enrich --systems snes
./romcurator metadata enrich --systems snes --execute
```

Enrichment handles inventory, local media links, remaining downloads and XML.
Use `--offline --execute` to link local files and cached descriptions without
provider requests. The existing `media complete snes` workflow additionally
reports final coverage. Continue with
[everyday workflows](WORKFLOWS.md) for single-ROM tests, status meanings and recovery.
All [individual tools](COMMANDS.md) remain available through `--advanced-help`.

## Preview and transfer

Pick or edit a [device profile](PROFILES.md), then:

```bash
./romcurator export sync --device r36s --systems snes --dest /run/media/user/SDCARD/roms
./romcurator export sync --device r36s --systems snes --dest /run/media/user/SDCARD/roms --execute
```

Export sync handles inventory, selection, frontend preparation and transfer in
order. Review the first command's preview before executing the second. Save the
destination in the profile to omit it next time. [ES-DE setup](WORKFLOWS.md#device-setup)
also needs media and gamelist roots.
