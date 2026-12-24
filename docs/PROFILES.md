# Device profiles and selection

[Documentation index](README.md) · [Project overview](../README.md)

Choose which systems and games belong on each device.

- [Device Profiles](#device-profiles)
- [Editing a profile](#editing-a-profile)
- [Selection rules](#selection-rules)

## Device Profiles

Device profile rules live in:

```text
profiles/
```

Current profiles:

- `batocera.yaml`: bartop arcade cabinet — i5-8500T, 1 stick, 12 buttons, wireless keyboard+trackpad
- `steamdeck.yaml`: Steam Deck LCD — EmuDeck, dual analogue + trackpads
- `r36s.yaml`: R36S handheld — 640×480, dual analogue, 100 games/system cap
- `r39max.yaml`: R39 Max handheld — 720×720 square screen, dual analogue
- `odroidgosuper.yaml`: Odroid Go Super — UnofficialOS RK3326 layout, 854×480, dual analogue

Print and validate all profiles:

```bash
python3 romcurator.py device list
```

Inspect one profile and its target folder aliases:

```bash
python3 romcurator.py device show --device r36s
```

Profiles drive export planning and manifest generation.

## Editing a profile

Profiles are YAML files in [profiles/](../profiles/). `target` selects the device
layout. `include_systems` and `exclude_systems` use canonical keys. Region preference,
selection rules, hardware controls and an optional `rsync.dest` define what gets
selected and where it is transferred.

A small custom profile saved as `profiles/my-handheld.yaml` could contain:

```yaml
name: my-handheld
target: r36s
include_systems: [snes, gba]
exclude_systems: []
preferred_region: [USA, Europe, Japan]
max_games_per_system: 100
selection:
  include_beta: false
  include_proto: false
  include_hacks: false
rsync:
  dest: /run/media/user/SDCARD/roms
```

`name` identifies the profile; `target` reuses a layout from
[mappings/layouts/](../mappings/layouts/). Omit `max_games_per_system` for no cap.
Set `include_systems: all` to include every canonical system, then use exclusions
to narrow it. Preview this example with `python3 romcurator.py export plan --device my-handheld`.

Inspect a shipped profile before copying it for a new device:

```bash
python3 romcurator.py device show --device r36s
python3 romcurator.py device add-systems --device r36s --systems snes,gba
python3 romcurator.py device remove-systems --device r36s --systems snes
python3 romcurator.py export plan --device r36s --systems snes,gba
```

`device add-systems` and `device remove-systems` write the profile immediately; they are not
dry-run commands. For a profile that includes all systems, removal adds exclusions.
Use `device list` to validate canonical keys after editing.

## Selection rules

Profile `selection:` keys that drive export filtering:

The per-run `--from`, `--to` and `--mame-versions` overrides apply to
`export plan`, `export build` and `export refresh`. For the full `export sync`
workflow, save those rules in the profile instead.

| Key | Type | Default | Description |
|-----|------|---------|-------------|
| `include_beta` | bool | `false` | Include beta ROMs |
| `include_proto` | bool | `false` | Include prototype ROMs |
| `include_hacks` | bool | `false` | Include ROM hacks |
| `include_translations` | bool | `true` | Include fan translations |
| `arcade_dedupe` | bool | `true` | Group MAME clones by parent — export one ROM per unique game |
| `arcade_skip_non_playable` | bool | `true` | Skip mechanical (AWP/fruit machine/pachinko) ROMs. BIOS and device ROMs are always exported regardless — many games depend on them at runtime (e.g. `neogeo.zip` for all Neo Geo games). |
| `arcade_exclude_controls` | list | `[]` | Skip arcade games needing listed MAME control types (e.g. `[wheel, spinner, trackball, lightgun]`). Has no effect until `metadata import-arcade` is run from a full `mame -listxml` source. |
| `mame_versions` | list | *(off)* | Restrict arcade ROMs to machines present in these versioned romsets (e.g. `[mame2003, mame2003-plus]`). Requires `metadata import-arcade --version` for each listed version. Non-arcade systems are unaffected. |
| `year_from` | int | *(off)* | Skip games released before this year. Games with no year data always pass. Can be overridden per-run with `--from YEAR`. |
| `year_to` | int | *(off)* | Skip games released after this year. Games with no year data always pass. Can be overridden per-run with `--to YEAR`. |
| `min_rating` | number | *(off)* | Skip ROMs with a real IGDB score below this value. Unrated ROMs (`total_rating = 0`) and ROMs with no ROMM record always pass. |
| `identified_only` | bool | `false` | Skip ROMs that ROMM considers unidentified. ROMs with no ROMM record always pass. |
| `compat_chip` | string | *(off)* | Enable hardware compatibility filtering using compat lists for this chip (e.g. `rk3326`). |
| `compat_min_playability` | string | `Ok` | Minimum playability level to include. Levels: `Good` > `Ok` > `Ok/Medium` > `Medium` > `Mediocre` > `None`. |
| `compat_include_unlisted` | bool | `true` | Include ROMs with no compatibility entry (unlisted = unpenalised). |
| `compat_unlisted_exclude` | list | `[]` | Systems where only confirmed-compatible ROMs pass — unlisted ROMs are excluded. Use for systems with high compat list coverage (e.g. `[dreamcast, naomi, atomiswave, saturn]`). |

ROMM-based filters require `metadata refresh` to have been run first. If the `romm_roms`
table is empty, `min_rating` and `identified_only` have no effect.

Compatibility filters require `metadata import-compat` to have been run first (see [compatibility](COMPATIBILITY.md)).

See [arcade filtering](ARCADE.md) and [hardware compatibility](COMPATIBILITY.md)
for the imports behind these rules. Preview the result with
`export plan --device PROFILE` before
[building an export manifest](EXPORTS.md).

The Odroid Go Super profile uses `target: unofficialos`, based on the official
RK3326 games-path table. Use canonical keys in profile lists: `msx`, `msx2plus`
and `plus4`, even when NAS folders are `msx1`, `msx2+` and `cplus4`. The target
layout handles device names. Systems missing a verified route are reported and
skipped during a whole-profile sync; an explicit unsupported scope is refused.
See [layout differences](NAS_LAYOUT.md#batocera-and-unofficialos).

## Device-to-NAS filename associations

A profile can store reviewed per-ROM paths under
`reconciliation.associations.gba`. These are incoming metadata associations,
separate from system folder routes and export selection. Payload identity is
still verified. See [reviewed filename associations](DEVICE_RECONCILIATION.md#reviewed-filename-associations)
for the format and safety rules.
