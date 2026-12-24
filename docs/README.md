# Documentation

[Project overview](../README.md) · [All commands](COMMANDS.md)

Start with [getting started](GETTING_STARTED.md) for installation and a first
run, then use [functional commands](CLI.md) for grouped CLI help and the
consolidation workflow, or [everyday workflows](WORKFLOWS.md) for the guided menu.
The guides below also cover individual compatibility tools.

## Library and device workflows

| I want to… | Read |
| --- | --- |
| Find a command by task, compare incoming data or export a device selection | [Functional commands](CLI.md) |
| Configure NAS paths, local overrides or credentials | [Configuration](CONFIGURATION.md) |
| Build the master catalog and inspect ROMs, metadata, media references or hashes | [Master catalog](MASTER_CATALOG.md) · [Legacy reports](INVENTORY.md) |
| Check folder mappings or discover systems | [Systems and discovery](SYSTEMS.md) |
| Arrange the shared NAS library and media folders | [NAS layout catalog](NAS_LAYOUT.md) |
| Choose games and systems for a device | [Device profiles](PROFILES.md) |
| Preview a selection and build file lists | [Export manifests](EXPORTS.md) |
| Transfer ROMs or apply device curation back to the NAS | [Device transfer and curation](DEVICE_SYNC.md) |
| Import descriptions, ratings and identification from ROMM | [ROMM metadata sync](ROMM_SYNC.md) |
| Review the collection for cleanup candidates | [Curation reports](CURATION.md) |

## Media and maintenance

| I want to… | Read |
| --- | --- |
| Audit missing media, fetch one game or link media into XML | [Media workflow](MEDIA.md) |
| Configure ROMM media or understand ES-DE limits | [ROMM media setup](ROMM_MEDIA.md) |
| Use ScreenScraper directly instead of ROMM | [Optional ScreenScraper adapter](SCRAPING.md) |
| Rename, normalize or clean existing media | [Media maintenance](MEDIA_MAINTENANCE.md) |
| Compress/check archives, deduplicate ROMs or generate playlists | [Archive maintenance](ARCHIVE_MAINTENANCE.md) |
| Import MAME data, filter romset versions or compare DATs | [Arcade and DAT tools](ARCADE.md) |
| Filter games using hardware compatibility lists | [Compatibility](COMPATIBILITY.md) |

## Reference

- [Command reference](COMMANDS.md): all CLI commands, guide links and write behavior.
- [Feature map](FEATURE_MAP.md): all original tools, workflow equivalents and guided-interface gaps.
- [Architecture and development](DEVELOPMENT.md): module responsibilities and checks.

Examples assume the repository root and an active virtual environment. Paths and
device destinations are examples; configure yours before executing a workflow.

- [Review missing GBA games](DEVICE_REVIEW.md): individual restore/keep-off choices,
  UUID-bound decisions and variant review.
- [Import device metadata/media](DEVICE_RECONCILIATION.md): incoming bootstrap
  reconciliation, saved reports, duplicate handling and bidirectional-sync limits.
