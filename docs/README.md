# Documentation

[Project overview](../README.md) · [All commands](COMMANDS.md)

Start with [getting started](GETTING_STARTED.md) for installation and a first
run, then use [functional commands](CLI.md) for grouped CLI help and the
consolidation workflow, or [everyday workflows](WORKFLOWS.md) for the guided menu.
The task guides use the grouped routes; [the feature map](FEATURE_MAP.md) lists
original compatibility names. Global path options precede the group, and action
options follow the action.

## Library and device workflows

| I want to… | Read |
| --- | --- |
| Find a command by task, compare incoming data or export a device selection | [Functional commands](CLI.md) |
| Configure NAS paths, local overrides or credentials | [Configuration](CONFIGURATION.md) |
| Build the catalog, inspect reports, verify hashes, discover systems or check folder mappings | [Inventory](INVENTORY.md) |
| Arrange the shared NAS library and media folders | [NAS layout catalog](NAS_LAYOUT.md) |
| Choose games and systems for a device | [Device profiles](PROFILES.md) |
| Preview a selection and build file lists | [Export manifests](EXPORTS.md) |
| Consolidate cartridge ROMs from a card into the master | [Incoming ROM import](IMPORT.md) |
| Import missing metadata/media for matching device ROMs | [Incoming metadata import](DEVICE_RECONCILIATION.md) |
| Review missing GBA games and per-card restore/keep-off decisions | [Card review](DEVICE_REVIEW.md) |
| Transfer ROMs or apply device curation back to the NAS | [Device transfer and curation](DEVICE_SYNC.md) |
| Import descriptions, ratings and identification from ROMM | [ROMM metadata sync](ROMM_SYNC.md) |
| Review the collection for cleanup candidates | [Curation reports](CURATION.md) |

## Media and maintenance

| I want to… | Read |
| --- | --- |
| Audit missing media, fetch one game or link media into XML | [Media workflow](MEDIA.md) |
| Compare media folders and copy missing artwork, videos or manuals | [Media consolidation](MEDIA.md#compare-and-copy-missing-media) |
| Fix case-only media filename collisions without losing artwork or XML links | [Case consolidation](MEDIA_MAINTENANCE.md#metadata-consolidate-case) |
| Consolidate mixed ScummVM launchers and detected folder copies | [ScummVM consolidation](MEDIA_MAINTENANCE.md#metadata-consolidate-scummvm) |
| Map copied media from differently named raw/ZIP ROMs before orphan cleanup | [Media rescue](MEDIA.md#map-differently-named-media-before-cleanup) |
| Configure ROMM media or understand ES-DE limits | [ROMM media setup](ROMM_MEDIA.md) |
| Use ScreenScraper directly instead of ROMM | [Optional ScreenScraper adapter](SCRAPING.md) |
| Rename, normalize or clean existing media | [Media maintenance](MEDIA_MAINTENANCE.md) |
| Compress/check archives, deduplicate ROMs or generate playlists | [Archive maintenance](ARCHIVE_MAINTENANCE.md) |
| Verify and recycle entirely zero-filled GBA ROMs | [Zero-filled cleanup](ARCHIVE_MAINTENANCE.md#roms-clean-zero) |
| Import MAME data, filter romset versions or compare DATs | [Arcade and DAT tools](ARCADE.md) |
| Filter games using hardware compatibility lists | [Compatibility](COMPATIBILITY.md) |

## Reference

- [FAQ](FAQ.md): common errors, including duplicate gamelist entries and automatic cleanup.
- [Command reference](COMMANDS.md): all CLI commands, guide links and write behavior.
- [Feature map](FEATURE_MAP.md): all original tools, workflow equivalents and guided-interface gaps.
- [Architecture and development](DEVELOPMENT.md): module responsibilities and checks.

Examples assume the repository root and an active virtual environment. Paths and
device destinations are examples; configure yours before executing a workflow.
