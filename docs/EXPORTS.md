# Export selection and manifests

[Documentation index](README.md) · [Project overview](../README.md)

Build a selection once, inspect it, then transfer the selected files to a device.

For everyday use, [device sync](WORKFLOWS.md#update-a-device) handles this sequence
and generates filtered frontend output automatically. This page documents the
individual legacy manifest tools.

- [Preview the selection](#preview-the-selection)
- [Write a manifest](#write-a-manifest)
- [Refresh after changing a profile](#refresh-after-changing-a-profile)
- [Override filters for a run](#override-filters-for-a-run)
- [Multi-Disc Game Support](#multi-disc-game-support)

## Preview the selection

```bash
python3 romcurator.py explain r36s
python3 romcurator.py explain r36s --systems snes,gba
python3 romcurator.py build r36s
```

`explain` shows per-system selection counts, filter reasons, missing profile
systems, and space estimates including a media preview. `build` defaults to a
dry run. Selection uses [profile rules](PROFILES.md), filename tags and any
imported [ROMM](ROMM_SYNC.md), [arcade](ARCADE.md) or [compatibility](COMPATIBILITY.md)
metadata. Games without optional metadata follow the profile's fallback rules.

## Write a manifest

```bash
python3 romcurator.py build r36s --execute
python3 romcurator.py build r36s --with-metadata --execute
```

The export directory contains file lists, not a second ROM library:

```text
<exports>/r36s/
  manifest.json
  snes.files
  gba.files
```

`manifest.json` records the profile and each system's NAS and device folders.
Each `.files` list contains paths relative to that system's NAS folder.
`rom-rsync` reads these lists and sources files directly from the NAS.
Generating a manifest never copies or hardlinks ROM data.

`--with-metadata` adds matching local media and existing gamelists. The current
export supports flat media folders. For nested media, filtered per-device
gamelists and ES-DE filename-based media deployment, use [device sync](WORKFLOWS.md). An
included gamelist is the existing NAS XML, so it can contain games outside the
selection. See [media integration](MEDIA.md) before relying on frontend exports.

## Refresh after changing a profile

```bash
python3 romcurator.py build r36s --execute
python3 romcurator.py sync r36s --with-metadata --execute
python3 romcurator.py sync r36s --prune --yes --execute
```

Re-running `build` replaces the generated manifests. `build --rebuild --execute`
first clears the existing manifest files. `sync --prune` removes stale system
manifest files and requires `--yes`; it does not remove NAS ROMs. These operations
update the export plan. Device transfers are a separate [rom-rsync step](DEVICE_SYNC.md).

## Override filters for a run

```bash
python3 romcurator.py explain r36s --from 1990 --to 1999
python3 romcurator.py build r36s --systems snes,gba --execute
python3 romcurator.py explain r36s --mame-versions mame2003-plus
```

Year and MAME overrides also work with `build` and `sync`. MAME version filtering
needs the corresponding [versioned DAT imports](ARCADE.md).

## Multi-Disc Game Support

The inventory parser detects disc tags from filenames and stores them in a `disc` column:

```text
Final Fantasy VII (Europe) (Disc 1).cue  →  disc = "(Disc 1)"
Final Fantasy VII (Europe) (Disc 2).cue  →  disc = "(Disc 2)"
```

Supported patterns: `(Disc N)`, `(Disk N)`, `(Side A/B)`, `(Tape N)`, `(Part N)`.

During export, each disc is treated as an independent selection slot, so all discs
of a multi-disc game are included rather than only the first one being picked.
