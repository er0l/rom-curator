# Curation reports

[Documentation index](README.md) · [Project overview](../README.md)

Find candidates to review for library cleanup or a smaller device selection. These reports do not remove ROMs.

## curate-report

Surface low-value ROMs by size — or, with `--top`, best-rated games — using
cached ROMM/IGDB metadata. **Read-only — no files are moved or modified.**

```bash
python3 romcurator.py curate-report                        # full sweep, low-value mode
python3 romcurator.py curate-report --systems ps2,psp       # scoped, faster
python3 romcurator.py curate-report --rating-threshold 60 --limit 50

python3 romcurator.py curate-report --top                   # best-rated games instead
python3 romcurator.py curate-report --top --systems switch --limit 50
python3 romcurator.py curate-report --top --rating-threshold 90   # only the very best
```

For each system, every ROM/game is checked against `romm_roms`. Default mode
flags removal candidates:

| Reason | Meaning |
|---|---|
| `no ROMM match` | No `romm_roms` record at all for this file |
| `unidentified` | ROMM has a record but could not match it to IGDB metadata |
| `low rating (N)` | Identified with a real IGDB `total_rating` below `--rating-threshold` (default 50). `total_rating = 0` (ROMM's "no votes yet" placeholder) is never treated as a low score. |

Candidates are listed largest-first per system with a per-system subtotal and
a grand total of potential space savings.

`--top` flips the criteria and the sort order: only ROMs ROMM identified with
a real `total_rating` at or above `--rating-threshold` (default **80** in
this mode) are shown, sorted highest-rated first — a quick way to see what's
actually worth keeping or prioritising for a device build.

Both modes are capped at `--limit` per system (default 25).

**Multi-disc games** on flat (non-folder-based) systems are grouped by title
so a game's `.iso`/`.chd`/`.cso` disc files are shown as one item with a
combined size ("2 files (multi-disc)"), not one row per disc. Companion
files (`.m3u`, `.cue`, `.gdi`, `.sub`, `.sbi`, `.mds`) are excluded entirely
— ROMM matches each disc and the `.m3u` playlist as separate records with
the same rating, which would otherwise pollute the list with near-zero-size
duplicate "games".

**Folder-based systems** (switch, scummvm, dos, dreamcast, saturn, windows,
megacd) are supported — each game's subfolder (ROM + updates/DLC) is grouped
and summed as one item, and matched against ROMM by folder/title name rather
than raw filename, since that's how ROMM stores `fs_name` for these platforms
(the same approach `gen-gamelist` uses).

**Arcade/MAME sub-systems** (`arcade`, `mame2003-plus`, `cps1`, `cps2`, `cps3`,
`neogeo`, `naomi`, `naomi2`, `atomiswave`) are excluded from the default
full sweep in both modes — MAME romsets have essentially no per-file
ROMM/IGDB coverage. Pass `--systems arcade` explicitly to include them anyway
(expect mostly empty results).

Neither mode is a verdict — IGDB rating reflects crowd opinion, not yours.
Low-value mode will flag genuinely good niche/import-only titles right
alongside actual filler; top mode can miss a beloved cult game that never
accumulated IGDB votes. Move entries you agree with to the recycle bin
manually (or with `dedup-roms`/`zip-roms` workflows where applicable) after
reviewing.

Like `report`, output is saved to a timestamped file under `paths.reports`
when configured.
