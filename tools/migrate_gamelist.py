"""Relocate entries after moving a nested ROM collection (preview by default).

Run from the repository root with python -m tools.migrate_gamelist --help.
"""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

from core.gamelist import write_gamelist
from core.media import MEDIA_FIELDS, read_gamelist, safe_path


def digest(path: Path) -> str:
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def signature(element: ET.Element) -> bytes:
    element = deepcopy(element)
    for child in element.iter():
        if child.text is not None and not child.text.strip():
            child.text = None
        child.tail = None
    return ET.tostring(element, encoding='utf-8')


def relative(root: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        path = path.relative_to(root)
    safe_path(root, path.as_posix())
    return path


def migrate(source: Path, destination: Path, prefix: str, *, execute: bool = False,
            report_path: Path | None = None, verbose: bool = False) -> dict:
    """Copy assets, publish destination, then remove only verified source entries.

    Duplicate XML entries are retained verbatim; missing assets remain references
    and are reported. A retry after destination publication is safe.
    """
    source = source.absolute()
    destination = destination.absolute()
    for directory in (source, destination):
        # Check ancestor symlinks as well as the final directory.
        safe_path(Path(directory.anchor), directory.relative_to(directory.anchor).as_posix())
        if not directory.is_dir():
            raise ValueError(f'Not an existing directory: {directory}')
    if source == destination or source in destination.parents or destination in source.parents:
        raise ValueError('Source and destination must be separate, non-nested directories')
    prefix_path = relative(source, prefix)
    if not prefix_path.parts or prefix_path == Path('.'):
        raise ValueError('A nonempty former subfolder prefix is required')
    src_xml = safe_path(source, 'gamelist.xml')
    dst_xml = safe_path(destination, 'gamelist.xml')
    if not src_xml.is_file():
        raise ValueError(f'Missing source XML: {src_xml}')
    original = read_gamelist(src_xml)
    previous = read_gamelist(dst_xml)
    remaining, incoming = deepcopy(original), deepcopy(previous)
    original_xml_hash = digest(src_xml)
    destination_xml_hash = digest(dst_xml) if dst_xml.exists() else None
    report = {'status': 'preview', 'source': str(source), 'destination': str(destination),
              'prefix': prefix_path.as_posix(), 'entries': [], 'missing_media': [],
              'blocked': [], 'duplicate_paths': {}, 'copies': []}
    media_tags = {tag for tag, _ in MEDIA_FIELDS}
    copies = {}
    existing = Counter(signature(game) for game in incoming.findall('game'))
    consumed = Counter()
    selected = []
    for index, game in enumerate(original.findall('game')):
        value = (game.findtext('path') or '').strip()
        try:
            old_path = relative(source, value)
            new_path = old_path.relative_to(prefix_path)
        except ValueError:
            continue
        try:
            if not new_path.parts or len(game.findall('path')) != 1:
                raise ValueError('Expected one game path with a filename')
            rom = safe_path(destination, new_path.as_posix())
            if not rom.exists():
                raise ValueError(f'Moved ROM is missing: {new_path}')
            changed = deepcopy(game)
            changed.find('path').text = './' + new_path.as_posix()
            game_copies = {}
            missing = []
            for child in changed:
                if child.tag not in media_tags or not (child.text or '').strip():
                    continue
                asset = relative(source, child.text.strip())
                try:
                    relocated = asset.relative_to(prefix_path)
                except ValueError:
                    relocated = asset
                if not relocated.parts:
                    raise ValueError('Empty media path')
                origin = safe_path(source, asset.as_posix())
                target = safe_path(destination, relocated.as_posix())
                child.text = './' + relocated.as_posix()
                if not origin.exists():
                    missing.append({'game': value, 'field': child.tag, 'path': str(origin),
                                    'destination': str(target)})
                    continue
                if not origin.is_file():
                    raise ValueError(f'Media is not a regular file: {origin}')
                checksum = digest(origin)
                if target.exists() and (not target.is_file() or digest(target) != checksum):
                    raise ValueError(f'Destination media collision: {target}')
                item = (origin, target, checksum)
                prior = copies.get(str(target)) or game_copies.get(str(target))
                if prior and prior[2] != checksum:
                    raise ValueError(f'Two different assets map to: {target}')
                game_copies[str(target)] = item
            key = signature(changed)
            # Existing entries must match fully; never merge/overwrite a conflict.
            same_path = [g for g in previous.findall('game')
                         if (g.findtext('path') or '').removeprefix('./') == new_path.as_posix()]
            if same_path and key not in existing:
                raise ValueError(f'Destination XML has different metadata: {new_path}')
            consumed[key] += 1
            if consumed[key] > existing[key]:
                incoming.append(changed)
            selected.append(index)
            copies.update(game_copies)
            report['missing_media'].extend(missing)
            report['entries'].append(new_path.as_posix())
            if verbose:
                print(f'  migrate {value} -> ./{new_path}', flush=True)
        except (ValueError, OSError) as error:
            report['blocked'].append({'game': value, 'reason': str(error)})
    counts = Counter(report['entries'])
    report['duplicate_paths'] = {k: v for k, v in counts.items() if v > 1}
    report['copies'] = [{'source': str(a), 'destination': str(b), 'sha256': c}
                        for a, b, c in copies.values()]
    selected_indices = set(selected)
    for index, game in enumerate(list(remaining.findall('game'))):
        if index in selected_indices:
            remaining.remove(game)
    if report_path is None and execute:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        report_path = destination / '.curator-backups' / f'migration-{stamp}.json'
    if report_path is not None:
        report_path = report_path.absolute()
        if report_path.exists() or report_path.is_symlink():
            raise ValueError(f'Report already exists: {report_path}')
        # Reports must never replace an XML, asset or ROM.
        if report_path.suffix.lower() != '.json':
            raise ValueError('Report filename must end in .json')
        safe_path(Path(report_path.anchor), report_path.relative_to(report_path.anchor).as_posix())
        report_path.parent.mkdir(parents=True, exist_ok=True)
        with report_path.open('x') as handle:
            json.dump(report, handle, indent=2)
    print(f"Migration {'EXECUTE' if execute else 'PREVIEW'}: {len(selected)} entries; "
          f"{len(copies)} referenced media files; {len(report['missing_media'])} missing references; "
          f"{len(report['blocked'])} blocked entries; {len(report['duplicate_paths'])} duplicate paths", flush=True)
    if execute and selected:
        for number, (origin, target, checksum) in enumerate(copies.values(), 1):
            if verbose or number == 1 or number % 100 == 0:
                print(f'Verifying/copying media {number}/{len(copies)}: {target.name}', flush=True)
            if digest(origin) != checksum:
                raise ValueError(f'Source media changed: {origin}; source XML retained')
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                # Exclusive creation prevents overwriting an existing asset.
                try:
                    with target.open('xb') as output, origin.open('rb') as input_file:
                        shutil.copyfileobj(input_file, output)
                except Exception:
                    # Retain partial files for inspection; retry detects collisions.
                    raise
            if digest(target) != checksum:
                raise ValueError(f'Media verification failed: {target}; source XML retained')
        if digest(src_xml) != original_xml_hash:
            raise ValueError('Source XML changed; source entries retained')
        current_hash = digest(dst_xml) if dst_xml.exists() else None
        if current_hash != destination_xml_hash:
            raise ValueError('Destination XML changed; source entries retained')
        write_gamelist(dst_xml, incoming, expected=previous)
        if Counter(signature(g) for g in read_gamelist(dst_xml).findall('game')) != Counter(
                signature(g) for g in incoming.findall('game')):
            raise ValueError('Destination XML verification failed; source entries retained')
        # Destination is complete before the independently backed-up source write.
        write_gamelist(src_xml, remaining, expected=original)
        report['status'] = 'complete'
    elif execute:
        report['status'] = 'no_changes'
    if report_path:
        # Original plan remains available even after an interrupted run.
        print(f'Report: {report_path}', flush=True)
        if execute:
            with report_path.open('w') as handle:
                json.dump(report, handle, indent=2)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path, help='Old system directory containing gamelist.xml')
    parser.add_argument('--destination', required=True, type=Path, help='Existing directory containing the moved ROMs')
    parser.add_argument('--prefix', required=True, help='Former ROM subfolder relative to source')
    parser.add_argument('--report', type=Path, help='New JSON report path (automatic on execute)')
    parser.add_argument('--execute', action='store_true', help='Copy media and migrate XML entries with backups')
    parser.add_argument('--verbose', action='store_true', help='Print each selected entry')
    args = parser.parse_args()
    try:
        report = migrate(args.source, args.destination, args.prefix, execute=args.execute,
                         report_path=args.report, verbose=args.verbose)
        return 1 if report['blocked'] else 0
    except (OSError, ValueError, ET.ParseError) as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
