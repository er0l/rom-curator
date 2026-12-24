# Configuration and credentials

[Documentation index](README.md) · [Project overview](../README.md)

Configure NAS paths once and keep machine-specific values and credentials private.

- [Configuration precedence](#configuration-precedence)
- [Global path overrides](#global-path-overrides)
- [Credentials](#credentials)
- [Scan exclusions](#scan-exclusions)
- [External tools](#external-tools)

## Configuration precedence

Run commands from the repository root. The default file is
[config.yaml](../config.yaml). Settings are merged in this order:

1. Built-in defaults.
2. The YAML selected by `--config` (default `config.yaml`).
3. `config.local.yaml` beside that YAML, if present.
4. Explicit CLI path overrides.

Use `config.local.yaml` for private path overrides. Absolute paths avoid ambiguity
when moving between the laptop and NAS. The repository's relative mapping and
profile paths work when commands are run from its root.

```yaml
paths:
  roms: /mnt/storage/roms
  database: /mnt/storage/roms/.curator/inventory.sqlite
  exports: /mnt/storage/roms/.exports
  reports: /mnt/storage/roms/.curator/reports
  recycle_bin: /mnt/storage/recycle_bin
  mappings: mappings/systems.yaml
  profiles: profiles

scan:
  incremental: true
  ignore_hidden: true
  follow_symlinks: false
  excluded_extensions: config/excluded_extensions.yaml
```

Device review saves per-card decisions under `paths.exports/.device-state` by
default. Optional `paths.device_state` selects a dedicated shared location outside
the card ROM root. This state is separate from the inventory and full sync
baselines; see [card review](DEVICE_REVIEW.md).

Device reconciliation caches verified ROM payload hashes locally under
`$XDG_CACHE_HOME/rom-curator/` or `~/.cache/rom-curator/`. To override this, set
`paths.payload_hash_cache` to a dedicated SQLite file outside both NAS/device ROM
roots. Preview runs populate it too; `--no-hash-cache` disables cache access and
`--rehash` forces fresh reads. See [payload caching](DEVICE_RECONCILIATION.md#reusing-verified-payload-hashes).

Review the comments in `config.yaml` for parsing flags, ROMM pagination/download
limits, direct ScreenScraper settings and cross-title deduplication exceptions.
ROMM's server-side `config.yml` is a separate file; see [ROMM media setup](ROMM_MEDIA.md).

## Global path overrides

Global arguments go **before** the subcommand:

```bash
python3 romcurator.py --roms ./roms-test --database /tmp/curator-test.sqlite metadata status
python3 romcurator.py --config config.yaml --exports /tmp/curator-exports export plan --device r36s
```

Select a different configuration file with `--config PATH`; private
`config.local.yaml` is still loaded beside the selected file. Grouped device
selection is an action option, for example `export plan --device r36s`, and
belongs after the action rather than among these global overrides.

Available path overrides: `--roms`, `--database`, `--exports`, `--reports`,
`--recycle-bin`, `--mappings`, and `--profiles`.

## Credentials

```bash
cp .env.example .env
```

Set `ROMM_URL` and `ROMM_TOKEN` in `.env` for [ROMM synchronization](ROMM_SYNC.md)
and media downloads. Upstream provider credentials normally belong on the ROMM
server. Only the optional [direct ScreenScraper provider](SCRAPING.md) needs
ScreenScraper variables in rom-curator's `.env`. Never commit credentials.

## Scan exclusions

Inventory ignores common operating-system clutter, save/state files and selected
non-ROM directories. Hidden entries are skipped by default. Review
[excluded_extensions.yaml](../config/excluded_extensions.yaml) and system-specific
extension rules in [systems.yaml](../mappings/systems.yaml) before adding a new format.

## External tools

Base Python dependencies are listed in [requirements.txt](../requirements.txt).
[Device transfer](DEVICE_SYNC.md) requires `rsync` and, for remote destinations,
SSH. [Compatibility spreadsheet import](COMPATIBILITY.md) additionally needs
`openpyxl`. Use each command's `--help` for operation-specific requirements.
