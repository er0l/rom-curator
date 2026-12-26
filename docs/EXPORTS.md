# Export selection and manifests

[Documentation index](README.md) · [Project overview](../README.md)

Build a selection once, inspect it, then transfer the selected files to a device.

For everyday use, [export sync](WORKFLOWS.md#update-a-device) handles this sequence
and generates filtered frontend output automatically. This page documents the
individual legacy manifest tools, now exposed as `export build`, `export refresh`
and `export transfer`. They read the saved ROM-file index; run `inventory update`
after library changes before planning/building. The full `export sync` workflow
refreshes inventory itself.

- [Preview the selection](#preview-the-selection)
- [ScummVM launcher selection](#scummvm-launcher-selection)
- [Write a manifest](#write-a-manifest)
- [Refresh after changing a profile](#refresh-after-changing-a-profile)
- [Override filters for a run](#override-filters-for-a-run)
- [Multi-Disc Game Support](#multi-disc-game-support)

## Preview the selection

```bash
python3 romcurator.py export plan --device r36s
python3 romcurator.py export plan --device r36s --systems snes,gba
python3 romcurator.py export build --device r36s
```

`export plan` shows per-system selection counts, filter reasons, missing profile
systems, and space estimates including a media preview. `export build` defaults to a
dry run. Selection uses [profile rules](PROFILES.md), filename tags and any
imported [ROMM](ROMM_SYNC.md), [arcade](ARCADE.md) or [compatibility](COMPATIBILITY.md)
metadata. Games without optional metadata follow the profile's fallback rules.

## ScummVM launcher selection

ScummVM exports use the same launcher ownership as enrichment. When
`.curator-scummvm.json` exists, only its listed launchers and their inventoried
game-folder components are selected. Unlisted folder copies and other launcher
files remain on the NAS and are excluded from the export. Without a manifest,
top-level `.svm`/`.scummvm` files identify games and their owned folders.

Counts and game caps apply to launchers, including retained review entries.
Multiple selected launchers sharing a folder transfer the common data once;
capping the selection does not include the other launchers accidentally.
Unresolved folder ownership, changed manifest hooks, missing indexed components
or launchers absent from inventory stop planning with a review/refresh error.
Resolve the reported issue before exporting; game data is never removed.

Use `export sync` for filtered XML and media referencing the selected launchers.
This selection does not convert launcher contents for a different firmware;
see [ScummVM launcher formats](MEDIA_MAINTENANCE.md#metadata-consolidate-scummvm).

## Write a manifest

```bash
python3 romcurator.py export build --device r36s --execute
python3 romcurator.py export build --device r36s --with-metadata --execute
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
`export transfer` reads these lists and sources files directly from the NAS.
Generating a manifest never copies or hardlinks ROM data.

`--with-metadata` adds matching local media and existing gamelists. The current
export supports flat media folders. For nested media, filtered per-device
gamelists and ES-DE filename-based media deployment, use [export sync](WORKFLOWS.md). An
included gamelist is the existing NAS XML, so it can contain games outside the
selection. See [media integration](MEDIA.md) before relying on frontend exports.

## Refresh after changing a profile

```bash
python3 romcurator.py export build --device r36s --execute
python3 romcurator.py export refresh --device r36s --with-metadata --execute
python3 romcurator.py export refresh --device r36s --prune --yes --execute
```

Re-running `export build` replaces the generated manifests. Add `--rebuild` to
clear existing manifest files first. The `export refresh` example with
`--prune --yes --execute` removes stale system manifest files; it does not remove
NAS ROMs. These operations update the export plan. Device transfers are a
separate [export transfer step](DEVICE_SYNC.md).

## Override filters for a run

```bash
python3 romcurator.py export plan --device r36s --from 1990 --to 1999
python3 romcurator.py export build --device r36s --systems snes,gba --execute
python3 romcurator.py export plan --device r36s --mame-versions mame2003-plus
```

Year and MAME overrides also work with `export build` and `export refresh`. MAME version filtering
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
