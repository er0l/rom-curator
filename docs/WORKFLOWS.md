# Everyday workflows

[Documentation index](README.md) · [Project overview](../README.md)

Use these task workflows instead of remembering the individual tool sequence.
Run from the repository root with the virtual environment active. `./romcurator`
and `python3 romcurator.py` run the same application.

This page covers the guided menu and existing task workflows. The preferred
grouped routes are `metadata enrich --systems SYSTEMS` for whole-system XML/media
enrichment and `export sync --device PROFILE` for outgoing updates. `library refresh SYSTEMS`
and `media complete SYSTEMS` keep positional system lists; do not replace those
with `--systems`. See [functional commands](CLI.md) for the full
inventory/import/enrichment/export sequence and [all options](COMMANDS.md).

- [Guided menu](#guided-menu)
- [Inspect readiness](#inspect-readiness)
- [Refresh the library](#refresh-the-library)
- [Complete media](#complete-media)
- [Update a device](#update-a-device)
- [Device setup](#device-setup)
- [Previews and recovery](#previews-and-recovery)
- [Advanced tools](#advanced-tools)

## Guided menu

```bash
./romcurator
```

Startup displays a compact inventory report and readiness status from the saved
index. Choose library status, library refresh, media completion, device update,
maintenance or the categorized tool reference. The menu asks for the scope, runs a
preview, and requires you to type `execute` before applying changes. EOF or Ctrl-C
stops the menu. Without a terminal, running without a command prints the same
status/report summary instead of waiting for input. Use explicit commands for scripts;
they never ask menu questions. `--help` still displays command help.

The maintenance menu also offers reports, deduplication, ZIP compression and
multi-disc playlists. Legacy orphan cleanup is preview-only here; full XML
ownership hardening remains necessary before making its execution a guided task.

## Inspect readiness

```bash
./romcurator status
```

Shows the saved inventory's games/files, system count, total size and five largest
systems, followed by NAS availability, inventory observations, ROMM configuration/cache,
profile errors and last successful workflow transfers. Startup uses the same summary.
It does not save a report, contact ROMM or devices, scan media, or create an inventory.
The full `inventory details` command retains its extension, region, duplicate and size breakdowns;
Maintenance > inventory report can generate that detailed saved report.
An inventory timestamp is the latest observed
file, not proof that every system is current. Use a scoped media preview for gaps.

## Refresh the library

```bash
./romcurator library refresh snes
./romcurator library refresh snes --execute
./romcurator library refresh snes,gba --offline --execute
```

Refresh performs incremental inventory first, then updates the ROMM metadata cache
if credentials are configured. No ROM files are changed. Omit the systems argument
for all present mapped folders. Unknown or unavailable requested folders stop the
workflow before scanning. Check missing mounts with `status`.

`--offline` skips ROMM. Preview also stays offline and describes the proposed cache
refresh. ROMM synchronization currently refreshes the whole ROMM cache even when
the local inventory scan is scoped. A ROMM error stops the workflow; an inventory
stage already completed remains saved and can be safely rerun.

## Complete media

```bash
./romcurator media complete snes
./romcurator media complete snes --execute
./romcurator media complete --rom 'snes/Super Mario World (USA).zip' --execute
./romcurator media complete snes --offline --execute
./romcurator media complete snes --types image,screenshot,manual --execute
```

The workflow refreshes the scoped inventory, reuses local media, downloads missing
ROMM resources, integrates XML and checks final coverage. Default types are image,
video and manual. A single-ROM path is absolute or relative to the configured ROM
root; its system is inferred automatically. Shared sibling ownership checks still
run to avoid giving one game's media to another game.

With no ROMM credentials, or with `--offline`, execution only links local media and
cached ROMM descriptions. It needs no separate inventory or gamelist command.
Existing user text/custom fields are preserved, and changed NAS XML is backed up.
For whole systems, `media complete` and `metadata enrich` now use the same local-first
pipeline, including cached MAME and direct-provider text. `metadata enrich --systems snes --execute` refreshes inventory, adds unlisted ROMs, links local media and asks
ROMM only for remaining gaps; add `--offline` to disable provider requests.

The final coverage separates linked, unlinked, missing, invalid and ambiguous
assets. Missing resources may be unavailable upstream and are reported without
making the run an error. Invalid/ambiguous media and download failures return a
nonzero exit status. See [ROMM media setup](ROMM_MEDIA.md) for upstream configuration.
This workflow does not trigger a ROMM server scan.

## Update a device

```bash
./romcurator export sync --device r36s
./romcurator export sync --device r36s --systems snes,gba --execute
./romcurator export sync --device r36s --dest /run/media/user/SDCARD/roms --execute
```

Inventory, selection, manifests and frontend files are prepared in the necessary
order. There is no separate build step. Profile region, rating, arcade and hardware
compatibility rules remain in effect. Import specialist DAT/compatibility data
once using the existing tools when those profile filters need it.

Only selected games enter the generated device gamelists. Nested media and shared
arcade roots are supported. Game-level custom XML and text are retained; folder
entries are not currently exported. Invalid/ambiguous media is omitted and reported.
For EmulationStation, filtered XML and referenced assets go into the device ROM
tree. For ES-DE, XML and filename-based media go into their separate configured
roots. The NAS XML is not changed by device preparation.

Device sync never downloads additional media or contacts ROMM. Run media completion
first if you want more assets. It never deletes extra device files. Existing
frontend files replaced by rsync are backed up under the destination root's
`.curator-backups/<timestamp>/`. Run the workflow while the frontend is closed so
it does not rewrite the same XML. Generated XML replaces the device XML: personal
device favorites/play statistics are not merged yet, but the previous XML is backed
up. NAS user fields remain the source of the generated metadata.

## Device setup

Use the [device profile](PROFILES.md) to remember a destination:

```yaml
rsync:
  dest: /run/media/user/SDCARD/roms
```

For a Steam Deck/EmuDeck profile (`target: emudeck`), ES-DE is selected automatically.
Add the actual roots from that device's settings, for example:

```yaml
rsync:
  dest: deck@steamdeck:/home/deck/Emulation/roms
frontend:
  kind: es-de
  media_dest: deck@steamdeck:/home/deck/ES-DE/downloaded_media
  gamelists_dest: deck@steamdeck:/home/deck/ES-DE/gamelists
```

These paths are examples, not detected EmuDeck defaults. ES-DE's media root can
be customized, and its normal gamelist location is separate from the ROM tree.
See the [ES-DE user guide](https://gitlab.com/es-de/emulationstation-de/-/raw/master/USERGUIDE.md#manually-copying-game-media-files).
Set `frontend.kind: emulationstation` for XML/media alongside ROMs.

Override ES-DE roots for one run using `--media-dest` and `--gamelists-dest`.
Local roots must already exist and be separate from the NAS library and each other.
Create the intended folders after mounting the device. SSH uses existing OpenSSH
configuration; remote parent directories must exist. `rsync` is required.

## Previews and recovery

Task workflows preview by default. Previews scan into a temporary SQLite snapshot
and create temporary frontend staging files; no persistent inventory, NAS XML,
exports or device files are changed. Device preview runs rsync in dry-run mode,
including remote connections when configured. Copying a large database and checking
NAS media can take time and need temporary disk space. Stage/progress messages show
what is happening. Execution rechecks current state rather than applying stale output.

Completed downloads and transfers are reusable on rerun. There is no rollback of
already finished stages if a later stage fails. A successful device transfer writes
`<exports>/<profile>/last-sync.json`, recording destination, timestamp and exact ROM
manifest. Failed transfers leave the last successful receipt intact. This receipt
is currently for inspection; legacy `import review-deletions` still consumes legacy build
manifests, so use the documented `export build`/`export transfer` workflow for
legacy NAS back-curation.

## Advanced tools

```bash
./romcurator --advanced-help
python3 romcurator.py metadata enrich --systems snes --execute
```

All existing individual tools remain available with their existing behavior.
Menu > All tools by function lists every original command, shows its equivalent
workflow or remaining gap, and displays command help without executing it.
See the [complete feature map](FEATURE_MAP.md) for which tools have guided execution
and which are advanced-only; not every specialist command has a guided form yet.
The new device workflow uses its own temporary manifests and frontend adapter;
legacy `export build`/`export transfer` retain their existing media export limitations.

## Bring scraping back from a device

`import metadata --device odroidgosuper --systems amigacd32` previews incoming metadata/media
using verified ROM identity. Select several systems with a comma-separated list,
or omit `--systems` for all present profile systems. With `--execute`, it fills missing NAS values and
saves a report. This bootstrap mode does not write to the device, import ROMs,
establish a sync baseline or infer deletions. See [the reconciliation guide](DEVICE_RECONCILIATION.md)
for commands, duplicate handling and current limits. The guided device menu
offers the same import workflow.

Use `--source /media/card/roms` for the incoming ROM root and
`--report /tmp/import-preview.json` for an optional new preview report. Hash-cache
and verbose flags belong to this incoming action; `export sync` is outgoing only.


## Review missing card games

After incoming GBA reconciliation, use **Device > Review GBA decisions** in the
menu, or `device review PROFILE --systems gba`. Start from the saved
reconciliation JSON, leave unknown deletion intent undecided, and select restores
or keep-off choices individually. Preview saves choices; execution applies only
those selected actions. See [the card review guide](DEVICE_REVIEW.md) for commands,
card binding, outbound-sync guards and partial-failure recovery.
