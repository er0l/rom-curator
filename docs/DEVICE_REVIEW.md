# Review missing GBA games on a card

[Documentation index](README.md) · [Incoming metadata](DEVICE_RECONCILIATION.md) · [Device transfer](DEVICE_SYNC.md)

Use `device review` after incoming GBA reconciliation. It creates an individual
decision list from the reconciliation report and current files. All new items
start **undecided**. Creating a review does not restore ROMs or change exclusions.
Text and media conflicts remain in the reconciliation report; this review covers
ROM presence and variant decisions. Missing games are card gamelist entries whose
ROM files are absent; NAS-only games are not treated as historical deliveries.

This delivery supports local mounted GBA cards on Linux. `findmnt` must report a
filesystem UUID. The UUID and ROM directory's path within the filesystem bind
saved decisions to the card, independently of its mountpoint. Cloned filesystems
with the same UUID are treated as the same logical card.

## Prepare a review

```bash
./romcurator device review odroidgosuper --systems gba \
  --dest /run/media/erol/STORAGE/games-internal/roms \
  --from-report /tmp/gba-reviewed-associations-applied.json \
  --output /tmp/gba-device-review.json
```

Use a saved reconciliation report for this profile and these ROM roots.
Missing-file observations are refreshed. ROM differences and unmatched variants
are carried forward as previously reported issues, not newly asserted content
comparisons. Run reconciliation again to update those classifications after
changing ROMs. The review embeds the relevant report snapshot, so it remains
usable if the original report in `/tmp` is later removed.

An explicit output must be a new file outside both ROM roots. Without `--output`,
a unique private file is saved in `paths.reports`. Review JSON contains filenames,
metadata titles and card identity; keep it private.

## Make individual decisions

The guided menu offers **Prepare or update a device > Review GBA decisions**.
Paste a review or reconciliation JSON path, choose the actions, and confirm
execution after reviewing them. Undecided items stay unchanged.

The scriptable equivalent opens an existing review:

```bash
./romcurator device review odroidgosuper --systems gba \
  --dest /run/media/erol/STORAGE/games-internal/roms \
  --review /tmp/gba-device-review.json --interactive
```

| Choice | Meaning |
| --- | --- |
| `u` — undecided | Leave this item and any previously saved policy unchanged |
| `r` — restore | Copy its associated NAS ROM to the missing card path; available only with a unique live source and matching file representation |
| `k` — keep-off | Retain the NAS ROM and record an exclusion for this card |
| `i` — include | Clear an earlier exclusion, allowing a later ordinary sync; do not copy a ROM now |
| `b` — keep-both | Acknowledge a reported variant while retaining both libraries; do not import, replace or rename ROMs |
| `d` — keep-device | Acknowledge an unmatched card ROM and leave it there; this does not import it into the NAS |
| `q` | Finish choosing; unreviewed items stay undecided |

Only applicable choices are displayed. Missing games with no available NAS copy
cannot be restored automatically. Keep-both applies when both associated variants exist, not to missing files.
Unmatched card-only entries instead offer keep-device. Existing resolutions are shown separately from new decisions.

Without `--execute`, interactive choices are saved to a new review only. To apply
a saved review, use its printed filename:

```bash
./romcurator device review odroidgosuper --systems gba \
  --dest /run/media/erol/STORAGE/games-internal/roms \
  --review /path/to/saved-choices.json --execute
```

You can edit each item's `decision` in JSON instead. Other evidence must remain
unchanged. Applying stale ROM observations, XML, card identity or saved state is
refused. Opening an earlier outcome without `--execute` starts a fresh review
from its embedded snapshot; completed actions are not replayed. A stale preview
opened for further review likewise resets new decisions to undecided. The
original reconciliation file is not required. Refresh the reconciliation itself
when you want updated content-difference classifications.
To undo keep-off, make a fresh review and choose restore or include.

## What execution changes

Restores verify the NAS payload, stage a copy on the card, verify it, and publish
without overwriting an existing file. Originals on the NAS remain unchanged.
The card's existing XML entry, scraped media, favorites and play history remain
in place. Missing parent directories can be recreated. Card filesystems must
support hard links for atomic publication; this is supported by the current
UnofficialOS ext4 card. A failed publication leaves existing ROMs untouched.

Decisions persist under `paths.device_state`, defaulting to
`paths.exports/.device-state/PROFILE/`. State and outcome reports are private
JSON. A restore records a per-item payload receipt; this is **not a complete sync
baseline** and does not establish what was copied historically. Applying no
choices creates no initial device state.

Ordinary **`export sync --device PROFILE`** reads this card's keep-off list before selection and
frontend generation. It refuses to proceed when registered review state still
contains undecided games or preserved variants: the current outbound frontend
export would otherwise replace the card gamelist. Continue using targeted
review restores while those issues remain. Full variant-preserving outbound
sync and complete bidirectional baselines are future work.

These decisions are not consumed by the legacy manifest actions `export build`,
`export refresh` or `export transfer`. Use the task workflow for card-specific decisions. Remote
outbound sync cannot identify the mounted card and is refused when saved
per-card state needs to be honored.

There are no NAS deletion or card overwrite choices. A filesystem UUID, missing
file, or old export manifest alone does not prove an intentional deletion.

## Partial failures

Execution preflights the selected observations and free space, then journals each
completed action. Successful restores are retained after later failures; check
`status`, `applied` and `failure` in the output report. Create a fresh review to
retry remaining items. A card restore may have completed just before a state-save
failure, so inspect the outcome and current files rather than rerunning an old
review blindly. Concurrent state updates use a lock; files changing during
copying are refused.
