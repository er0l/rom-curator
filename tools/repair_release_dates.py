"""One-time recovery of invalid dates introduced after a known gamelist backup.

Run with python -m tools.repair_release_dates --help. Preview is offline;
execution reads fresh ROMM metadata and atomically backs up the current XML.
"""

import argparse
from copy import deepcopy
from pathlib import Path

import httpx

from core.dates import gamelist_year, release_year
from core.gamelist import game_entries, write_gamelist
from core.media import read_gamelist, readonly_database
from core.romm_media import RommMedia
from core.romm_sync import _flatten_rom
from romcurator import load_config


def candidates(original, current, root: Path):
    """Only dates absent in the backup and invalid in the current XML qualify."""
    before = game_entries(original, path_root=root)
    result = []
    for key, game in game_entries(current, path_root=root).items():
        previous = before.get(key)
        date = (game.findtext('releasedate') or '').strip()
        if previous is not None and not (previous.findtext('releasedate') or '').strip() and date and release_year(date) is None:
            result.append((key, game))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backup', type=Path, required=True)
    parser.add_argument('--gamelist', type=Path, required=True)
    parser.add_argument('--system', required=True, help='Canonical system, e.g. snes')
    parser.add_argument('--config', type=Path, default=Path('config.yaml'))
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    current = read_gamelist(args.gamelist)
    staged = deepcopy(current)
    selected = candidates(read_gamelist(args.backup), staged, args.gamelist.parent)
    print(f'{len(selected)} invalid dates introduced since the backup; all other XML values will be preserved.', flush=True)
    if not selected or not args.execute:
        return
    config = load_config(args.config.resolve())
    database = Path(config['paths']['database']).expanduser()
    if not database.is_absolute():
        database = args.config.resolve().parent / database
    connection = readonly_database(database)
    try:
        records = [dict(row) for row in connection.execute('SELECT * FROM romm_roms WHERE canonical_system=?', (args.system,))]
    finally:
        connection.close()
    repaired = cleared = 0
    with httpx.Client(timeout=30) as client:
        provider = RommMedia.from_config(config, client)
        for index, (key, game) in enumerate(selected, 1):
            matches = [r for r in records if r['fs_name'] == Path(key).name]
            if len(matches) != 1:
                raise ValueError(f'Cannot uniquely associate {key} with ROMM; no XML written')
            record = matches[0]
            data = provider.get_json(f"/api/roms/{int(record['romm_id'])}")
            if not isinstance(data, dict) or data.get('id') != record['romm_id'] or data.get('fs_name') != record['fs_name']:
                raise ValueError(f'ROMM identity mismatch for {key}; no XML written')
            normalized = _flatten_rom(data, {record['platform_slug']: args.system}, 0)
            date = gamelist_year(normalized['year'])
            element = game.find('releasedate')
            if date:
                element.text = date
                repaired += 1
            else:
                game.remove(element)
                cleared += 1
            if index % 25 == 0 or index == len(selected):
                print(f'Checked {index}/{len(selected)} dates', flush=True)
    changed = write_gamelist(args.gamelist, staged, expected=current)
    print(f'Repaired {repaired}; cleared {cleared} invalid dates without a valid source; XML changed={changed}. Previous XML backed up.')


if __name__ == '__main__':
    main()
