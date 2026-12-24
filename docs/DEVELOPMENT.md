# Architecture and development

[Documentation index](README.md) · [Project overview](../README.md)

A map of the codebase and the checks to run when changing it.

- [Source modules](#source-modules)
- [Validate changes](#validate-changes)
- [Documentation changes](#documentation-changes)

## Source modules

| Location | Responsibility |
| --- | --- |
| [romcurator.py](../romcurator.py) | CLI arguments, configuration and command dispatch; lazy imports for tools |
| [core/cli_groups.py](../core/cli_groups.py) | Functional command groups, compatibility routes and argument normalization; copies existing parsers to preserve execution controls |
| [core/](../core/) | Inventory scanning, SQLite storage, filename parsing, system mappings, profile selection, exports, ROMM, media and gamelist integration |
| [tools/](../tools/) | Archive/media maintenance, reports, gamelist commands and device transfer workflows |
| [mappings/systems.yaml](../mappings/systems.yaml) | Canonical systems, NAS folders, extension and folder rules |
| [mappings/layouts/](../mappings/layouts/) | Frontend/device folder aliases, including ROMM platform mapping |
| [mappings/compat/](../mappings/compat/) | Imported hardware compatibility data |
| [profiles/](../profiles/) | Per-device selection and transfer settings |
| [config/](../config/) | Supporting scan and metadata configuration |
| [tests/](../tests/) | Media, NAS-layout and ROMM regression tests |
| [docs/](./) | User workflows and command reference |

Inventory owns the local ROM index. Optional imports enrich that index. Profile
selection produces manifests, and transfer tools consume them. Media acquisition
and XML integration operate on the shared NAS library; device-specific ES-DE
media export is handled by the new device workflow.

Task orchestration lives in [core/workflows.py](../core/workflows.py), the guided
terminal menu in [core/menu.py](../core/menu.py), and filtered frontend staging in
[core/frontend_export.py](../core/frontend_export.py). Both entry points call the
same operations. Previews isolate inventory changes in temporary SQLite snapshots.
The legacy tool implementations and command names remain available.

## Validate changes

```bash
python3 romcurator.py inventory mappings
python3 romcurator.py device list
python3 -m unittest discover -s tests
```

For scanner and exporter work, use a small disposable ROM tree and isolated output paths:

```bash
python3 romcurator.py --roms ./roms-test --database /tmp/curator-test.sqlite inventory scan
python3 romcurator.py --roms ./roms-test --database /tmp/curator-test.sqlite --exports /tmp/curator-exports export plan --device r36s
```

Check dry runs and affected command output. Archive mutation checks must use
disposable fixtures. Preserve dry-run defaults, explicit execution flags,
recycle-bin behavior, and existing XML content. Never put credentials in fixtures
or documentation. Follow the repository's development instructions when contributing.

## Documentation changes

Keep the root README short. Add task instructions to the relevant guide, link
new commands from [the command reference](COMMANDS.md), and update
[the documentation index](README.md). Check links and command examples against
the current parser. [SCRAPING_PLAN.md](../SCRAPING_PLAN.md) is historical design
context; the media guides describe current behavior and remaining limits.

Incoming reconciliation for all profile systems lives in
[core/device_reconcile.py](../core/device_reconcile.py). Generic file, descriptor-dependency and directory identities live in
[core/rom_identity.py](../core/rom_identity.py); GBA retains uncompressed payload
comparison. The workflow verifies SHA-256 identities, stages missing NAS fields/media, and publishes backed-up
XML plus a JSON outcome report. This mode does not update inventory or establish
a bidirectional-sync baseline. Tests cover compressed/raw equivalence, concurrent
changes, duplicate ownership, path safety, preserved conflicts and idempotency.


Individual GBA card decisions live in [core/device_review.py](../core/device_review.py).
The workflow binds state to filesystem UUID plus the ROM root within that filesystem,
revalidates review observations, and journals non-overwriting restores and per-card
exclusions. Ordinary device sync applies those exclusions before export selection
and refuses registered unresolved/preserved variants. Review receipts are separate
from a full bidirectional baseline. Tests use isolated trees and mock card identity;
no live ROM changes are needed to validate the workflow.


Master observations live in [core/catalog.py](../core/catalog.py). Additive
`catalog_*` tables share the existing SQLite database; per-system savepoints
preserve earlier observations on failure. Scan/update refresh legacy ROM-file
rows for compatibility, while ROMM/MAME caches are preserved. Stored-file hashes
and game manifests are separate from normalized GBA payload-cache identities.
See [master catalog](INVENTORY.md) for schema, scope and failure semantics.
