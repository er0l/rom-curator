# Hardware compatibility filtering

[Documentation index](README.md) · [Project overview](../README.md)

Use community compatibility data to select games appropriate for a device.

- [Optional dependency](#optional-dependency)
- [RK3326 Hardware Compatibility Filtering](#rk3326-hardware-compatibility-filtering)
- [Import compatibility xlsx files](#import-compatibility-xlsx-files)
- [Enable in a profile](#enable-in-a-profile)

## Optional dependency

The spreadsheet importer needs `openpyxl`, which is not installed by the base requirements:

```bash
python3 -m pip install openpyxl
```

## RK3326 Hardware Compatibility Filtering

Community-tested compatibility lists for RK3326-based handhelds (R36S, R39 Max,
Odroid Go Super) can be imported and used to filter exports to ROMs that are
known to run acceptably on the hardware.

## Import compatibility xlsx files

Download compatibility spreadsheets (e.g. from
[GazousGit/R36S-Game-Compatibility-Lists](https://github.com/GazousGit/R36S-Game-Compatibility-Lists))
and import them:

```bash
python3 romcurator.py metadata import-compat Dreamcast.xlsx Saturn.xlsx N64.xlsx
python3 romcurator.py metadata import-compat *.xlsx --chip rk3326
python3 romcurator.py metadata import-compat SomeFile.xlsx --chip rk3326 --system psp
```

This writes compatibility YAML immediately, without `--execute`. `--system`
overrides auto-detection only when importing one spreadsheet; it is not a
comma-separated system filter. `--chip` defaults to `rk3326`.

Imported YAML files are saved under `mappings/compat/<chip>/`:

```text
mappings/compat/rk3326/
├── atomiswave.yaml   ← matched by ROM filename stem
├── dreamcast.yaml    ← matched by normalised game title
├── n64.yaml
├── naomi.yaml
├── nds.yaml
├── psp.yaml
└── saturn.yaml
```

The importer auto-detects:

- Which system the file covers (from filename keywords)
- Which column contains game names and which contains the ROM identifier
- Whether to match by filename stem (Atomiswave/Naomi) or normalised title
  (Dreamcast/Saturn/N64/PSP/NDS)

Playability levels (highest to lowest): `Good`, `Ok`, `Ok/Medium`, `Medium`,
`Mediocre`, `None`.

## Enable in a profile

```yaml
selection:
  compat_chip: rk3326
  compat_min_playability: Ok        # include Good and Ok
  compat_include_unlisted: true     # games not in the list are not penalised
  compat_unlisted_exclude:          # strict mode for well-covered systems
    - atomiswave
    - naomi
    - dreamcast
    - saturn
```

With `compat_unlisted_exclude`, only games with a confirmed compatibility entry
pass for those systems — useful when the compat list is comprehensive enough
that an absent entry likely means untested/broken.

The `export plan` output includes a **Compat** column showing how many ROMs were
filtered per system.
