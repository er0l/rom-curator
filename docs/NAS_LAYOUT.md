# NAS ROM archive layout

[Documentation index](README.md) · [Project overview](../README.md) · [System mappings](SYSTEMS.md)

The NAS is the master library. Keep media with the ROM systems here and adapt
names/paths during device export. Batocera is the default naming reference;
UnofficialOS and ES-DE have their own export layouts. ES-DE on Steam Deck needs a separate media
layout; other EmulationStation targets use paths in `gamelist.xml`.

## Source of truth

`paths.roms` in `config.yaml` selects the archive root (currently
`/mnt/storage/roms`). Private installations can override paths using
`config.local.yaml` with the CLI's `--config` option. Global CLI options such as
`--roms` go before the command. `mappings/systems.yaml` defines each canonical
system's exact NAS path. `mappings/layouts/*.yaml` defines device folder aliases;
these aliases do not rename NAS folders.

Examples: NAS `3ds/` exports to EmuDeck `n3ds/`, NAS `megadrive/` to `genesis/`.
A valid system mapping does not imply every device supports that system. The
`profiles` command validates profile configuration independently.

## Batocera and UnofficialOS

The NAS keeps Batocera-style names such as `megacd`, `jaguar`, `lynx`, `msx1`,
`pico8`, `gx4000` and `cplus4`. Archive-specific folders such as `arcade` and
`cps1`–`cps3` remain in place. Selecting a target adapts export destinations;
it never moves or renames the source folders.

| NAS folder | Batocera destination | UnofficialOS RK3326 destination |
| --- | --- | --- |
| amiga500 / amiga1200 | amiga500 / amiga1200 | amiga (shared) |
| jaguar | jaguar | atarijaguar |
| lynx | lynx | atarilynx |
| megacd | megacd | megacd |
| msx1 | msx1 | msx |
| pico8 | pico8 | pico-8 |
| dos | dos | pc |
| neogeocd | neogeocd | neocd |
| supergrafx | supergrafx | sgfx |
| scummvm | scummvm | games |
| arcade / arcade/mame2003-plus | mame (shared) | arcade (shared) |
| cps1 / cps2 / cps3 | fbneo (shared) | cps1 / cps2 / cps3 |

Shared destinations produce one filtered gamelist in `device sync`. Conflicting
ROM/media paths stop the transfer. Folder routing does not convert arcade sets
or select a compatible emulator/core: keep the existing compatibility and profile
filters. BIOS files are support data and are not exported as a game system;
Batocera expects its BIOS directory at `/userdata/bios`, beside `/userdata/roms`.
Deploy BIOS separately. Device-specific ports and launch scripts also need review.

The layouts record their source revisions: [Batocera system definitions](https://github.com/batocera-linux/batocera.linux/blob/b8b43eb4b29fd66782c3b5cc0f3b2d141dafcea3/package/batocera/emulationstation/batocera-es-system/es_systems.yml)
and [UnofficialOS RK3326 games paths](https://github.com/RetroGFX/UnofficialOS/blob/226357964978ec6092c0759b8bac67d5ff24442b/documentation/PER_DEVICE_DOCUMENTATION/RK3326/SUPPORTED_EMULATORS_AND_CORES.md).
UnofficialOS mappings cover that documented hardware family; other releases may
differ. A system without a verified route is retained on the NAS and skipped by
export. Explicitly requesting it with `device sync --systems` produces an error.

## Directory organization

```text
<roms>/
  .curator/                        application metadata, not a ROM system
    inventory.sqlite              inventory and cached ROMM metadata
    reports/
  .exports/                       generated manifests, not a ROM system
  snes/
    Chrono Trigger (USA).sfc
    gamelist.xml
    images/
      Chrono Trigger (USA)-image.png
    screenshots/
      Chrono Trigger (USA).png
    videos/
      Chrono Trigger (USA)-video.mp4
    manuals/
      Chrono Trigger (USA)-manual.pdf
  psx/
    <existing game folders and launchers>
    images/
    videos/
    manuals/
    gamelist.xml
  arcade/
    <parent arcade ROMs>
    mame2003-plus/                 separately mapped nested system
      <child ROMs>
    images/                       shared media root for parent and child
    videos/
    manuals/
    gamelist.xml                  shared XML; child paths include subfolder
```

The configured database, reports, exports and recycle-bin paths take precedence
over these examples. The recycle bin defaults outside the ROM root, at
`/mnt/storage/recycle_bin`. Do not put unconfigured non-system folders alongside
system folders. The existing catalog explicitly maps `bios/` as a support entry;
it is not an ordinary game system. For additional visible support folders that
have no mapping, configure `scan.exclude_system_folders` explicitly for this check
and system discovery. Do not invent game system mappings to suppress failures.

Keep existing game folder structures, playlists and multi-disc launchers. A game's
supporting data directories are not extra systems. Nested system roots must be
explicitly mapped, as `mame2003-plus: {nas: arcade/mame2003-plus}` is today.

## Media and gamelists

Existing suffix names (`images/<title>-image.png`, `videos/<title>-video.mp4`) and
plain-stem layouts (`boxart/<stem>.png`, `snap/<stem>.mp4`) are supported by current
media tools. Preserve existing files; adopting this document does not require
renaming an archive. Full ROM stems, including region/revision tags, are preferred
for new assets to avoid collisions. Filenames and mapped paths are case-sensitive.

| Media | Recommended location | Gamelist field |
| --- | --- | --- |
| Primary image (cover by default) | `images/<stem>-image.<ext>` | `<image>` |
| Screenshot | `screenshots/<stem>.<ext>` | `<screenshot>` where supported |
| Logo | `images/<stem>-marquee.<ext>` | `<marquee>` |
| Video | `videos/<stem>-video.mp4` | `<video>` |
| PDF manual | `manuals/<stem>-manual.pdf` | `<manual>` |

Actual extensions must match actual formats. Current gamelist discovery handles
PNG/JPG/JPEG images and MP4/AVI/MKV videos. Frontend/theme support varies.
Manual gamelist generation and flat manual export are implemented. The shared
audit/scraper/gamelist resolver supports full-stem suffixes, collision detection
and nested media. Legacy normalization, cleanup and export have additional
boundaries; see [current media support](ROMM_MEDIA.md). Do not run normalization
solely to adopt this proposal.

Other recognized legacy cleanup folders include `snap`, `boxart`, `wheel`,
`cartart`, `mixart`, `logos`, `fanarts`, `backcovers`, `marquees` and `media`.
Recognition is command-specific today, which is why the scraping plan unifies it.
Do not treat all unlinked media as orphaned: other games or explicit XML paths
may own it. Inventory excludes media/document/XML extensions through
`config/excluded_extensions.yaml`; it never downloads media.

For Steam Deck, retain this NAS structure and translate during export to
`<ES-DE media root>/<target system>/{covers,screenshots,videos,manuals}/<ROM stem>.<ext>`.
Nested ROM directories are mirrored inside each media category. ES-DE media
lookup uses the ROM filename, while its gamelists still carry text metadata.
The media destination is configured in ES-DE; do not assume its default location
matches an EmuDeck installation. [Device sync](WORKFLOWS.md#device-setup) performs
this translation and deploys text XML to the configured ES-DE gamelist root.
See the [ES-DE guide](https://gitlab.com/es-de/emulationstation-de/-/raw/master/USERGUIDE.md#manually-copying-game-media-files).

## Checking the archive

```bash
# Validate mapping definitions and device alias references, without filesystem access
python3 romcurator.py mappings

# Compare the configured NAS root against mappings (read-only; no database needed)
python3 romcurator.py mappings --check-nas

# Compare routes for the Odroid running UnofficialOS
python3 romcurator.py mappings --check-nas --target unofficialos

# Use a different archive root
python3 romcurator.py --roms ./roms-test mappings --check-nas

# Require the complete mapping catalog to be physically present (usually unnecessary)
python3 romcurator.py mappings --check-nas --require-present

# Independently validate configured device profiles
python3 romcurator.py profiles
```

`--check-nas` checks root-level folders and explicit nested mapped paths. Namespace
containers that are not themselves systems are also inspected for unknown children.
It reports unmapped folders, case mismatches, duplicate/case-conflicting paths,
non-directory paths, ignored-but-mapped paths and symlinks. Symlinks are not
followed: supply the physical ROM root and physical system directories for this
check. Hidden directories follow `scan.ignore_hidden`; explicitly excluded names
follow `scan.exclude_system_folders`. Ordinary root files are not system folders.

Mapped systems absent from your collection are counted as unavailable, not errors,
unless `--require-present` is used. An inaccessible/missing root or zero recognized
systems fails, helping catch unavailable NAS mounts. This check cannot prove that
a partially populated root is the intended mount; verify mount health separately.
Errors return exit status 1; warnings alone do not fail. The target summary separates matching names, routed names, missing export mappings
and support folders. Naming differences and missing target routes do not fail NAS
validation. No files or database rows are changed, and no provider is contacted.

The checker deliberately does not recurse through game/media contents or guess
whether arbitrary folders within a mapped system are game folders or additional
systems. It does not audit media completeness, XML references or actual device
compatibility. Use `media-report` for the implemented local media/XML audit;
device-specific frontend validation remains separate work.

For an unmapped folder, either add a reviewed canonical/NAS mapping (and target
aliases where supported), correct the folder name explicitly, or exclude it if
it is genuinely support data. The checker does not rename or map folders for you.

## Complete configured system catalog

All paths below are relative to `paths.roms`. This catalog lists supported mapping
definitions, not a claim that these folders exist on any particular NAS.
Keep it synchronized with `mappings/systems.yaml`; the mapping tests check this.

| Canonical system | NAS folder |
| --- | --- |
| `3do` | `3do/` |
| `3ds` | `3ds/` |
| `ags` | `ags/` |
| `alg` | `alg/` |
| `amiga` | `amiga/` |
| `amiga1200` | `amiga1200/` |
| `amiga500` | `amiga500/` |
| `amiga600` | `amiga600/` |
| `amigacd32` | `amigacd32/` |
| `amstradcpc` | `amstradcpc/` |
| `amstradgx4000` | `gx4000/` |
| `android` | `android/` |
| `apple2` | `apple2/` |
| `apple2gs` | `apple2gs/` |
| `arcade` | `arcade/` |
| `astrocde` | `astrocde/` |
| `atari2600` | `atari2600/` |
| `atari5200` | `atari5200/` |
| `atari7800` | `atari7800/` |
| `atari800` | `atari800/` |
| `atarijaguarcd` | `atarijaguarcd/` |
| `atarist` | `atarist/` |
| `atarixegs` | `atarixegs/` |
| `atomiswave` | `atomiswave/` |
| `bbcmicro` | `bbcmicro/` |
| `bios` | `bios/` |
| `c128` | `c128/` |
| `c16` | `c16/` |
| `c64` | `c64/` |
| `capcom` | `capcom/` |
| `cdi` | `cdi/` |
| `channelf` | `channelf/` |
| `coleco` | `coleco/` |
| `cps1` | `cps1/` |
| `cps2` | `cps2/` |
| `cps3` | `cps3/` |
| `daphne` | `daphne/` |
| `doom` | `doom/` |
| `dos` | `dos/` |
| `dreamcast` | `dreamcast/` |
| `easyrpg` | `easyrpg/` |
| `famicom` | `famicom/` |
| `fds` | `fds/` |
| `fmtownsux` | `fmtownsux/` |
| `freej2me` | `freej2me/` |
| `gameandwatch` | `gameandwatch/` |
| `gamecube` | `gamecube/` |
| `gamegear` | `gamegear/` |
| `gb` | `gb/` |
| `gba` | `gba/` |
| `gbc` | `gbc/` |
| `intellivision` | `intellivision/` |
| `j2me` | `j2me/` |
| `jaguar` | `jaguar/` |
| `lowresnx` | `lowresnx/` |
| `lynx` | `lynx/` |
| `macintosh` | `macintosh/` |
| `mame2003-plus` | `arcade/mame2003-plus/` |
| `mastersystem` | `mastersystem/` |
| `megacd` | `megacd/` |
| `megadrive` | `megadrive/` |
| `megaduck` | `megaduck/` |
| `model2` | `model2/` |
| `model3` | `model3/` |
| `msx` | `msx1/` |
| `msx2` | `msx2/` |
| `msx2plus` | `msx2+/` |
| `msxturbor` | `msxturbor/` |
| `n64` | `n64/` |
| `n64dd` | `n64dd/` |
| `naomi` | `naomi/` |
| `naomi2` | `naomi2/` |
| `nds` | `nds/` |
| `neogeo` | `neogeo/` |
| `neogeocd` | `neogeocd/` |
| `nes` | `nes/` |
| `ngage` | `ngage/` |
| `ngp` | `ngp/` |
| `ngpc` | `ngpc/` |
| `odyssey` | `odyssey/` |
| `odyssey2` | `odyssey2/` |
| `openbor` | `openbor/` |
| `pc` | `pc/` |
| `pc88` | `pc88/` |
| `pc98` | `pc98/` |
| `pcengine` | `pcengine/` |
| `pcenginecd` | `pcenginecd/` |
| `pcfx` | `pcfx/` |
| `pgm2` | `pgm2/` |
| `pico8` | `pico8/` |
| `plus4` | `cplus4/` |
| `pokemini` | `pokemini/` |
| `ports` | `ports/` |
| `ps2` | `ps2/` |
| `ps3` | `ps3/` |
| `psp` | `psp/` |
| `psvita` | `psvita/` |
| `psx` | `psx/` |
| `samcoupe` | `samcoupe/` |
| `satellaview` | `satellaview/` |
| `saturn` | `saturn/` |
| `sc3000` | `sc-3000/` |
| `scummvm` | `scummvm/` |
| `sega32x` | `sega32x/` |
| `sg1000` | `sg-1000/` |
| `sgb` | `sgb/` |
| `snes` | `snes/` |
| `solarus` | `solarus/` |
| `stv` | `stv/` |
| `sufami` | `sufami/` |
| `supergrafx` | `supergrafx/` |
| `supervision` | `supervision/` |
| `switch` | `switch/` |
| `ti99` | `ti99/` |
| `tic80` | `tic-80/` |
| `uzebox` | `uzebox/` |
| `vectrex` | `vectrex/` |
| `vic20` | `vic20/` |
| `videopac` | `videopac/` |
| `virtualboy` | `virtualboy/` |
| `vmu` | `vmu/` |
| `wii` | `wii/` |
| `wiiu` | `wiiu/` |
| `windows` | `windows/` |
| `wolf` | `wolf/` |
| `wonderswan` | `wonderswan/` |
| `wonderswancolor` | `wonderswancolor/` |
| `x1` | `x1/` |
| `x68000` | `x68000/` |
| `xbox` | `xbox/` |
| `xbox360` | `xbox360/` |
| `zx81` | `zx81/` |
| `zxspectrum` | `zxspectrum/` |
