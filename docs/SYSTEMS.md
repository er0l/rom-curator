# Systems, mappings and folder discovery

[Documentation index](README.md) · [Project overview](../README.md)

Connect the NAS folder names to canonical system names and device layouts.

- [Mapping model](#mapping-model)
- [scan-systems](#scan-systems)
- [compare-systems](#compare-systems)
- [folder-check — find duplicates across folders](#folder-check--find-duplicates-across-folders)

## Mapping model

Use canonical keys such as `snes` in profiles and command filters. The NAS folder
is defined in [systems.yaml](../mappings/systems.yaml); target folder aliases live
in [mappings/layouts/](../mappings/layouts/). For example, a canonical arcade system
can use `arcade/` on the NAS and `mame/` on a handheld.

```bash
python3 romcurator.py mappings
python3 romcurator.py mappings --check-nas
python3 romcurator.py mappings --check-nas --target unofficialos
python3 romcurator.py mappings --check-nas --require-present
```

The first command prints the mapping matrix. The NAS check compares actual folders
with the mappings; `--require-present` also treats missing mapped folders as an
error. See the [NAS layout catalog](NAS_LAYOUT.md) for the complete folder tree,
media locations and validation workflow.

The NAS check also compares naming with Batocera by default. `--target` selects
another configured layout. Matching names, routed names, missing export mappings
and support folders are reported separately; none of these naming differences
requires renaming NAS directories. A missing export mapping means the tool has
no verified destination, rather than proving an emulator cannot run that system.

### System extension rules

Cartridge-based systems can declare an `extensions` list in `systems.yaml`:

```yaml
gb:
  nas: gb
  extensions: [gb]
gbc:
  nas: gbc
  extensions: [gbc, sgb]
gba:
  nas: gba
  extensions: [gba, agb, mb]
```

This powers [zip-check](ARCHIVE_MAINTENANCE.md#zip-check), which opens ZIP files in each
system folder and flags any inner file whose extension unambiguously belongs to
a different system — catching misplaced ROMs such as `.gbc` files inside `gb/`.

### Subpath NAS folders

A system's `nas:` entry in `systems.yaml` can be a subpath like
`arcade/mame2003-plus`. Inventory, export, and all other commands resolve it
automatically. When scanning the parent system (`arcade`), its subpath child
is skipped so files are never double-counted. The Batocera layout exports the
child to `mame`, with selected parent/child entries merged into one gamelist.
UnofficialOS instead uses `arcade`. These are shared destinations; device sync
refuses conflicting ROM or media paths rather than overwriting one source.

### Folder-based systems

Some systems store each game as a subfolder containing multiple files
(e.g. ScummVM data files, DOS games, Switch titles with update packages).
Two flags control how these are handled:

| Flag | Systems | Effect |
|------|---------|--------|
| `folder_based: true` | See `systems.yaml` | Game count uses unique subfolders instead of raw file count; exporter exports all files in a subfolder as one unit |
| `subfolder_exclude: true` | See `systems.yaml` | Subfolder files are untagged game data — excluded from region breakdown and duplicate detection |

Switch uses `folder_based` only (not `subfolder_exclude`) because its
depth-3 files are the actual ROM with proper No-Intro naming (including
region tags). Only depth-4+ files (`GameName/updates/`) are excluded.

## scan-systems

Scan the ROM root for subdirectories and compare against `mappings/systems.yaml`:

```bash
python3 romcurator.py scan-systems
```

Reports three categories:

| Category | Meaning |
|----------|---------|
| Known systems — folder present | In mappings and directory exists on disk |
| Known systems — folder absent | Defined in mappings but no directory found |
| Unknown folders | Directory exists but not in mappings — add to mappings or exclude |

Hidden directories (starting with `.`) are skipped automatically via
`scan.ignore_hidden`. Additional folders can be excluded permanently in
`config.yaml`:

```yaml
scan:
  exclude_system_folders: [.curator, .exports]
```

## compare-systems

Compare discovered system folders against one profile's `include_systems` list:

```bash
python3 romcurator.py compare-systems r36s
```

Shows three categories with ready-to-run hint commands:

| Category | Action hint |
|----------|------------|
| Included (folder present) | Already in sync |
| Not in profile but folder present | `profile-add` hint printed |
| In profile but folder missing | `profile-remove` hint printed |

Use `profile-add` and `profile-remove` to act on the suggestions:

```bash
python3 romcurator.py profile-add r36s amiga500,amiga1200
python3 romcurator.py profile-remove r36s megadrive
```

## folder-check — find duplicates across folders

Compare a source folder against a target folder to identify which files are already present before consolidating or deleting. **Read-only — no database changes, no files moved.**

```bash
python3 romcurator.py folder-check /mnt/storage/roms/cps1 /mnt/storage/roms/arcade
```

Each file in the source is categorised:

| Category | Meaning |
|----------|---------|
| ✓ Same name + size | Same filename and size; contents have not been verified |
| ⚠ Same name, different size | Same filename but different size; investigate before consolidating |
| ✗ Not in target | Only in source — would be lost if source folder is deleted |

Size mismatches are always printed. Add `--detail` to also list same-size and missing files:

```bash
python3 romcurator.py folder-check /mnt/storage/roms/cps1 /mnt/storage/roms/arcade --detail
```

Filter by extension (default: all common ROM extensions):

```bash
python3 romcurator.py folder-check /mnt/storage/roms/cps1 /mnt/storage/roms/arcade --ext zip,7z
```

Typical use: before consolidating separate sub-system folders (`cps1/`, `cps2/`, `neogeo/`) into a single `arcade/` folder, run `folder-check` on each to confirm all files are already present and flag any version mismatches.
