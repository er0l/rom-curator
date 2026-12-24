# Device transfer and NAS curation

[Documentation index](README.md) · [Project overview](../README.md)

Use an export manifest to copy games to a device or apply device-side curation back to the NAS.

For everyday device updates, use [export sync](WORKFLOWS.md#update-a-device) to
handle the full sequence and filtered frontend files. This page describes the
advanced manifest-based transfer and NAS curation commands.

For incoming device scraping, use the [incoming metadata/media reconciliation](DEVICE_RECONCILIATION.md).
It imports missing NAS metadata/media without overwriting device XML; full
bidirectional synchronization and NAS deletion reconciliation remain planned.
For missing GBA card ROMs, [device review](DEVICE_REVIEW.md) provides individual
restores and persistent per-card exclusions.

- [export transfer](#export-transfer)
- [import review-deletions](#import-review-deletions)

## export transfer

Sync curated ROMs from the NAS to a target device — a local SD card mount or a
networked device reachable via SSH.  Uses the manifest produced by
`export build --device <profile> --execute` and calls `rsync --files-from` for each system,
so only the curated ROM files are transferred and no intermediate copies exist.

```bash
# Dry-run (shows what would be transferred, no files sent)
python3 romcurator.py export transfer --device r36s  # uses rsync.dest from profile
python3 romcurator.py export transfer --device r36s --dest root@192.168.1.100:/recalbox/share/roms  # SSH override
python3 romcurator.py export transfer --device r36s --dest /run/media/user/SDCARD/roms  # SD card override

# Actually transfer
python3 romcurator.py export transfer --device r36s --execute

# Transfer only specific systems
python3 romcurator.py export transfer --device r36s --systems snes,gba --execute

# Transfer and remove files on the device not in the manifest (exact mirror)
python3 romcurator.py export transfer --device r36s --delete --execute
```

The manifest must exist (`export build --device <profile> --execute` first).
Each system is transferred with its own rsync call:

```
rsync --files-from=snes.files /mnt/storage/roms/snes/ <dest>/snes/
rsync --files-from=arcade.files /mnt/storage/roms/arcade/ <dest>/mame/
rsync --files-from=mame2003-plus.files /mnt/storage/roms/mame2003-plus/ <dest>/mame/
```

The destination defaults to `rsync.dest` in the profile yaml — set it once,
then omit `--dest` on every command.  `--dest` always overrides the profile
value when you need a different target (e.g. SD card vs WiFi):

```yaml
# profiles/r36s.yaml
rsync:
  # WiFi / SSH
  # dest: root@192.168.1.100:/recalbox/share/roms
  # SD card inserted into laptop (faster than WiFi on weak handhelds)
  dest: /run/media/erol/SDCARD/roms
```

SSH uses the standard OpenSSH client — `~/.ssh/config` entries, key agents,
and `IdentityFile` directives all work without any extra configuration here.

`--delete` is **opt-in**: without it, extra files already on the device are
left untouched. Enable it when you want the device to mirror the export exactly.

## import review-deletions

After syncing ROMs to a device and playing them, you may delete games you
don't enjoy. `import review-deletions` lists manifest ROMs missing from the
current device and offers an interactive prompt to recycle the NAS originals.
A missing file alone does not prove intentional deletion: verify the mounted
source and each candidate. This legacy review does not establish a two-way sync
baseline or consume the full `export sync` workflow's receipt.

```bash
# Dry-run — list candidates without prompting
python3 romcurator.py import review-deletions --device r36s  # uses rsync.dest from profile
python3 romcurator.py import review-deletions --device r36s --source root@192.168.1.100:/recalbox/share/roms  # SSH override
python3 romcurator.py import review-deletions --device r36s --source /run/media/user/SDCARD/roms  # SD card override

# Curate only specific systems
python3 romcurator.py import review-deletions --device r36s --systems arcade,snes

# Interactive curation
python3 romcurator.py import review-deletions --device r36s --execute
python3 romcurator.py import review-deletions --device r36s --systems snes --execute
```

`--source` defaults to `rsync.dest` in the profile yaml — the same path used
by `export transfer`, since both tools point at the device's ROM folder.

For each ROM found in the export but missing from the device, the tool shows:

```
[1/42]  [arcade]  1942.zip
  "1942"  (1984 • Shooter • Capcom)
  Move to NAS recycle bin? [y]es / [n]o / [a]ll yes / [q]uit:
```

| Key | Action |
|-----|--------|
| `y` | Move this ROM to the NAS recycle bin |
| `n` | Keep this ROM on the NAS |
| `a` | Move this and all remaining candidates |
| `q` | Stop — keep all remaining candidates |

The tool **never touches the device** — it only moves files on the NAS.
Files are moved to the recycle bin (not permanently deleted) so you can
recover mistakes.

The manifest must exist (`export build --device <profile> --execute` first). Device files are
listed using relative paths (`<device_folder>/<filename>`) matching the
manifest's `device_folder` values, so local and SSH sources compare correctly
regardless of their root path.

See [export manifests](EXPORTS.md) for selection and build options. `--delete` is an opt-in rsync deletion on the destination; those removals do not use the NAS recycle bin. Review the dry run against the correct mounted device before executing.
