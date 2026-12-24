# Arcade metadata, MAME versions and DAT checks

[Documentation index](README.md) · [Project overview](../README.md)

Import arcade classification for selection, identify a romset version, and apply MAME-specific filters.

- [Arcade Classification](#arcade-classification)
- [MAME version romset filtering](#mame-version-romset-filtering)
- [DAT file storage convention](#dat-file-storage-convention)
- [roms check-dat — identify your romset version](#roms-check-dat--identify-your-romset-version)

## Arcade Classification

Import MAME machine metadata and classify arcade ROMs by sub-system:

```bash
python3 romcurator.py metadata import-arcade  # stream from installed mame binary
python3 romcurator.py metadata import-arcade --xml /path/to/mame.xml  # use cached XML file
python3 romcurator.py metadata import-arcade --reset  # wipe mame_machines before importing
```

Imports write SQLite immediately, without `--execute`. `--reset` clears the
full metadata table, or the selected version slice when combined with
`--version`. Import after inventory so existing ROM rows can be classified.

Report the cached classification for one canonical system:

```bash
python3 romcurator.py metadata arcade-report
python3 romcurator.py metadata arcade-report --system mame2003-plus --reports /tmp/curator-reports
```

The default system is `arcade`. The report prints statistics and saves a
timestamped file; it does not fetch MAME data or change ROMs.

## MAME version romset filtering

On lower-end devices (RK3326 and similar) only specific libretro cores work — typically `mame2003_libretro` and `mame2003_plus_libretro`, each of which supports a fixed frozen romset. Import those XMLs under a version label to restrict exports to compatible ROMs only:

```bash
python3 romcurator.py metadata import-arcade --xml mame2003.xml      --version mame2003
python3 romcurator.py metadata import-arcade --xml mame2003-plus.xml --version mame2003-plus
```

Then filter at export time:

```bash
python3 romcurator.py export build --device r36s --mame-versions mame2003,mame2003-plus --execute
```

Or bake the filter into the profile permanently:

```yaml
selection:
  mame_versions: [mame2003, mame2003-plus]
```

`--version` imports only store machine names (lightweight). Full metadata (for `metadata arcade-report` stats and control-type filtering) still requires a separate unversioned `metadata import-arcade` from a full MAME XML.

The `r36s`, `r39max`, and `odroidgosuper` profiles include `mame_versions` by default.

Generate a pre-computed `mame.xml` with:

```bash
mame -listxml > /tmp/mame.xml
```

After import, arcade ROMs in the inventory are classified into sub-system buckets:

| Sub-system | Source |
|------------|--------|
| `cps1` | `capcom/cps1.cpp` |
| `cps2` | `capcom/cps2.cpp` |
| `cps3` | `capcom/cps3.cpp` |
| `neogeo` | `neogeo/neogeo.cpp` |
| `naomi` | `sega/naomi.cpp` |
| `naomi2` | `sega/naomi2.cpp` |
| `atomiswave` | `sega/atomiswave.cpp` |
| `mame` | everything else |

**Export routing**: when a profile lists `cps2` (or any other sub-system) as a system, classified arcade ROMs are automatically routed to that folder in the export — without touching or reorganizing the master archive.

Arcade ROMs that don't match a requested sub-system fall back to the `arcade` folder (if `arcade` is in the profile).

Classification is stored in the `arcade_system` column of the `roms` table and the `mame_machines` table. Re-run `metadata import-arcade` to refresh after a MAME update.

## DAT file storage convention

Store MAME XML DAT files under `mame-xml/` using the libretro core name as the filename:

```text
mame-xml/
├── mame2000.xml        ← MAME 0.37b5
├── mame2003.xml        ← MAME 0.78
├── mame2003-plus.xml   ← MAME 0.78+ (mame2003-plus core)
├── mame2010.xml        ← MAME 0.139
├── mame2014.xml        ← MAME 0.159
├── mame2016.xml        ← MAME 0.174 (arcade only)
└── mame2016-home.xml   ← MAME 0.174 (home systems)
```

DAT files can be plain `.xml`/`.dat` or `.zip` archives containing one — both are accepted by `metadata import-arcade` and `roms check-dat`.

## roms check-dat — identify your romset version

Compare a ROM folder against one or more MAME XML DAT files to identify which version the romset is from. **Read-only — no database changes.**

```bash
python3 romcurator.py roms check-dat /mnt/storage/roms/arcade mame-xml/mame2016.xml
```

Check against multiple DATs at once for a side-by-side coverage comparison:

```bash
python3 romcurator.py roms check-dat /mnt/storage/roms/arcade \
    mame-xml/mame2003-plus.xml \
    mame-xml/mame2014.xml \
    mame-xml/mame2016.xml
```

Output columns:

| Column | Meaning |
|--------|---------|
| Machines (total) | Every entry in the DAT — parent ROMs plus all clones. In MAME, most games have many variants (regions, revisions, bootlegs) each with their own ROM file, so this count is much higher than the number of unique games. |
| Parents only | Unique games only — one entry per title, clones excluded. This is the real game count. |
| Matched in folder | How many of the DAT's entries (parents + clones) are physically present in your folder. |
| Folder match | **What % of your folder's files this DAT recognises.** This is the version indicator — the DAT with the highest value is most likely the source your romset came from. 100% means every file in your folder is known to this DAT. |
| Collection % | What % of the DAT's parent games you have. Low % = a small curated selection; 100% = a complete set. |
| Notes | Warnings: identical machine list to another DAT (mislabelled zip), or `← best match` when comparing multiple DATs. |

**Folder match vs Collection %** answer different questions:

- *"Which MAME version is my romset from?"* → look at **Folder match** (highest = source version)
- *"How complete is my collection?"* → look at **Collection %**

Example: a folder with 373 hand-picked games from a mame2016 romset would show ~98% Folder match for mame2016 (almost all files recognised) but only ~3% Collection % (373 out of 10,797 possible parent games).

When multiple DATs are compared, the best-matching one is flagged with `← best match` and a summary line is printed:

```
Best match: mame2016 — 98% of folder files recognised (368 / 373)
```

A 100% Folder match with no unmatched files means every filename was recognized.
Collection % separately reports parent-game coverage. Neither verifies ROM bytes,
archive contents or runtime compatibility; matching names alone cannot certify a
complete, valid romset:

```
│ mame2003-plus │  5257 │  2926 │  5256 │  100% │  100% │
Unmatched in any DAT: 0 files
```

DATs with identical machine lists are automatically flagged (e.g. a mislabelled zip).

Add `--detail` to list files in the folder that are not found in any DAT:

```bash
python3 romcurator.py roms check-dat /mnt/storage/roms/arcade mame-xml/mame2016.xml --detail
```
