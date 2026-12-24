# ROMM text metadata and cache

[Documentation index](README.md) · [Project overview](../README.md)

Import identification and descriptive metadata from your ROMM server for offline reports, selection and gamelists.

- [ROMM Metadata Sync](#romm-metadata-sync)
- [Media is a separate step](#media-is-a-separate-step)

## ROMM Metadata Sync

Fetch and cache ROMM metadata into `inventory.sqlite`:

```bash
python3 romcurator.py metadata refresh
python3 romcurator.py metadata refresh --reset  # wipe and re-sync
```

This action writes the SQLite cache immediately; it has no `--execute` or
`--systems` option. It refreshes the whole ROMM cache. For a previewable combined
inventory/cache workflow, use `library refresh SYSTEMS` and add `--execute` to
apply it; its ROMM stage still refreshes the whole cache.

ROMM metadata is stored in a `romm_roms` table and joined to the `roms` table
on `(canonical_system, filename)` at query time. Inventory scans and export builds use this local cache. Media commands can also
contact ROMM when explicitly invoked.

Requires `ROMM_URL` and `ROMM_TOKEN` in a `.env` file at the project root
(copy `.env.example` to `.env` and fill in both values).

Pagination size is configurable in `config.yaml` (default: 200 ROMs per page):

```yaml
romm:
  page_size: 200
```

Cached fields per ROM:

- `name` — ROMM display name
- `total_rating`, `aggregated_rating` — IGDB scores
- `is_identified` — whether ROMM matched this ROM to metadata
- `genres`, `themes`, `game_modes`, `player_count`
- `year`, `hltb_main`, `hltb_main_extra`, `hltb_completionist`
- `sibling_count`, `has_cover`, `regions`, `tags`
- `summary` — IGDB game description
- `developer`, `publisher` — from IGDB involved companies
- `url_cover` — cover image URL (used by `scrape fetch-romm`)
- `url_screenshots` — screenshot URLs (used by `scrape fetch-romm`)

After a sync, `Unresolved platforms: N` in the output means N ROMM platform
slugs did not match any canonical system in `mappings/layouts/romm.yaml`.
Those cache rows have `canonical_system = NULL` and cannot enrich matching
local inventory rows until the mapping is resolved. To fix: add the missing slug to `romm.yaml`.

## Media is a separate step

`metadata refresh` refreshes the local metadata cache; it does not download images,
manuals or videos. Continue with [media workflows](MEDIA.md) and
[ROMM media setup](ROMM_MEDIA.md) to fetch those resources.
