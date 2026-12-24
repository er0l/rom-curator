"""Rescue differently named cartridge media using verified raw/ZIP payload identity."""

from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import io
import json
import os
from pathlib import Path
from time import monotonic
import zipfile
import zlib

from core.media import MEDIA_FOLDERS, path_key, read_gamelist, safe_path
from core.metadata_compare import MetadataFile, _copy_missing, _destination, _hash, _root, _scan, _signature, _unchanged
from core.parser import parse_filename


MAX_PAYLOAD_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_BYTES = MAX_PAYLOAD_BYTES + 1024 * 1024
MEDIA_SUFFIXES = {
    '-screenshot': 'screenshot', '-backcover': 'backcover', '-cartart': 'cartart',
    '-marquee': 'marquee', '-manual': 'manual', '-fanart': 'fanart',
    '-image': 'image', '-thumb': 'thumbnail', '-video': 'video',
    '-boxart': 'image', '-wheel': 'marquee', '-logo': 'marquee',
    '-mixart': 'image', '-snap': 'video', '-disc': 'disc', '-box': 'image',
}
FOLDER_FIELDS = {
    'images': 'image', 'boxart': 'image', 'mixart': 'image', 'covers': 'image',
    'videos': 'video', 'snap': 'video', 'manuals': 'manual', 'pdfs': 'manual',
    'screenshots': 'screenshot', 'wheel': 'marquee', 'marquee': 'marquee',
    'marquees': 'marquee', 'logos': 'marquee', 'fanarts': 'fanart',
    'fanart': 'fanart', 'backcovers': 'backcover', 'cartart': 'cartart',
}
DESTINATIONS = {
    'image': ('images', '-image'), 'thumbnail': ('images', '-thumb'),
    'marquee': ('images', '-marquee'), 'fanart': ('images', '-fanart'),
    'video': ('videos', '-video'), 'manual': ('manuals', '-manual'),
    'screenshot': ('screenshots', ''), 'cartart': ('images', '-cartart'),
    'backcover': ('images', '-backcover'), 'disc': ('images', '-disc'),
}


def _roms(root: Path, extensions: set[str]) -> dict[str, MetadataFile]:
    result = {}
    casing = {}

    def failed(error: OSError) -> None:
        raise error

    excluded = {name.casefold() for name in MEDIA_FOLDERS} | set(FOLDER_FIELDS) | {
        'saves', 'save', 'states', 'savestates', 'savegames',
    }
    for directory, dirs, files in os.walk(root, followlinks=False, onerror=failed):
        dirs[:] = sorted(name for name in dirs if not name.startswith('.') and name.casefold() not in excluded)
        for name in dirs:
            if (Path(directory) / name).is_symlink():
                raise ValueError(f'Symlink ROM directories are not supported: {Path(directory) / name}')
        for name in sorted(files):
            path = Path(directory) / name
            if name.startswith('.') or path.suffix.casefold() not in extensions | {'.zip', '.7z', '.rar', '.gz'}:
                continue
            relative = path.relative_to(root).as_posix()
            path = safe_path(root, relative)
            if relative.casefold() in casing:
                raise ValueError(f'Ambiguous ROM path casing: {relative} / {casing[relative.casefold()]}')
            casing[relative.casefold()] = relative
            observed = path.stat(follow_symlinks=False)
            if not path.is_file():
                raise ValueError(f'ROM is not a regular file: {path}')
            result[relative] = MetadataFile(relative, observed.st_size, _signature(observed))
    return result


def _payload_hash(root: Path, item: MetadataFile, extensions: set[str]) -> str:
    path = _unchanged(root, item)
    if path.suffix.casefold() not in extensions | {'.zip'}:
        raise ValueError('Only raw cartridges and single-payload ZIP archives are supported')
    archive = path.suffix.casefold() == '.zip'
    limit = MAX_ARCHIVE_BYTES if archive else MAX_PAYLOAD_BYTES
    if item.size > limit:
        raise ValueError('ROM exceeds the bounded 64 MiB cartridge payload limit')
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as handle:
        if _signature(os.fstat(handle.fileno())) != item.signature:
            raise ValueError(f'ROM changed before reading: {path}')
        data = handle.read(limit + 1)
        if len(data) > limit or _signature(os.fstat(handle.fileno())) != item.signature:
            raise ValueError(f'ROM changed or exceeded its read limit: {path}')
    _unchanged(root, item)
    if archive:
        with zipfile.ZipFile(io.BytesIO(data)) as zipped:
            members = [member for member in zipped.infolist() if not member.is_dir()]
            if len(members) != 1 or Path(members[0].filename).suffix.casefold() not in extensions:
                raise ValueError('ZIP must contain exactly one supported cartridge payload')
            if members[0].file_size > MAX_PAYLOAD_BYTES:
                raise ValueError('ZIP payload exceeds 64 MiB')
            with zipped.open(members[0]) as payload:
                data = payload.read(MAX_PAYLOAD_BYTES + 1)
    if not data or len(data) > MAX_PAYLOAD_BYTES or not any(data):
        raise ValueError('Empty, zero-filled or oversized ROM payload')
    return hashlib.sha256(data).hexdigest()


def _payloads(root: Path, roms: dict[str, MetadataFile], extensions: set[str], *, progress) -> tuple[dict, list]:
    hashes = {}
    errors = []
    updated = monotonic()
    for number, (relative, item) in enumerate(sorted(roms.items()), 1):
        try:
            hashes[relative] = _payload_hash(root, item, extensions)
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
            errors.append({'rom': relative, 'reason': str(exc)})
        if number == len(roms) or number % 100 == 0 or monotonic() - updated >= 2:
            progress(f'  Verified {number}/{len(roms)} cartridge payloads in {root.name}')
            updated = monotonic()
    return hashes, errors


def _xml_media(source: Path) -> dict[str, set[tuple[str, str]]]:
    """Read explicit ownership without importing any text or personal fields."""
    xml = safe_path(source, 'gamelist.xml')
    result = defaultdict(set)
    for game in read_gamelist(xml).findall('game'):
        value = game.findtext('path')
        if not value:
            continue
        prefix = f'/storage/roms/{source.name}/'
        value = value.removeprefix(prefix)
        rom = path_key(value, source)
        safe_path(source, rom)
        for field in DESTINATIONS:
            media = game.findtext(field)
            if media:
                relative = path_key(media.removeprefix(prefix), source)
                safe_path(source, relative)
                result[relative].add((rom, field))
    return result


def _base(stem: str) -> tuple[str, str | None]:
    for suffix in sorted(MEDIA_SUFFIXES, key=len, reverse=True):
        if stem.casefold().endswith(suffix):
            return stem[:-len(suffix)], MEDIA_SUFFIXES[suffix]
    return stem, None


def _filename_kept(relative: str, names: set[str]) -> bool:
    stem = Path(relative).stem.casefold()
    base, _ = _base(stem)
    return stem in names or base in names


def _destination_name(rom: str, field: str, extension: str) -> str:
    path = Path(rom)
    folder, suffix = DESTINATIONS[field]
    return (Path(folder) / path.parent / (path.stem + suffix + extension.casefold())).as_posix()


def _save_report(path: Path, report: dict) -> None:
    # A report can include private library paths; never replace an existing file.
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, 'w') as handle:
        json.dump(report, handle, indent=2)
        handle.write('\n')


def map_media(source: Path, target: Path, *, system: str, extensions: set[str],
              execute: bool = False, detail: bool = False,
              report_path: Path | None = None, progress=print) -> dict:
    """Create canonical media copies only for unique, byte-verified ROM pairs."""
    source, target = _root(source), _root(target)
    if source.is_relative_to(target) or target.is_relative_to(source) or source.samefile(target):
        raise ValueError('Source and target must be separate, non-overlapping system directories')
    extensions = {'.' + extension.lower().lstrip('.') for extension in extensions}
    if not extensions or extensions & {'.zip', '.7z', '.rar', '.gz'}:
        raise ValueError('This action needs declared raw cartridge extensions for one system')
    if report_path:
        report_path = Path(os.path.abspath(report_path.expanduser()))
        safe_path(Path(report_path.anchor), report_path.relative_to(report_path.anchor).as_posix())
        if any(report_path.is_relative_to(root) for root in (source, target)):
            raise ValueError('Report must be outside both ROM roots')
        if report_path.exists():
            raise FileExistsError(f'Report already exists: {report_path}')
        if not report_path.parent.is_dir():
            raise FileNotFoundError(f'Report directory does not exist: {report_path.parent}')
    progress('Media mapping: EXECUTE — create verified copies; originals retained' if execute else
             'Media mapping: PREVIEW — no media, ROM or XML changes')
    progress('1/4 Index source and target cartridge ROMs')
    source_roms, target_roms = _roms(source, extensions), _roms(target, extensions)
    if not source_roms or not target_roms:
        raise ValueError('Both roots must contain cartridge ROMs for the selected system')
    progress('2/4 Compare raw payloads and uncompressed ZIP contents')
    source_hashes, source_errors = _payloads(source, source_roms, extensions, progress=progress)
    target_hashes, target_errors = _payloads(target, target_roms, extensions, progress=progress)
    progress(f'ROMs needing review: source={len(source_errors)}, target={len(target_errors)}')
    target_names = {name for rom in target_roms for name in
                    (Path(rom).stem.casefold(), parse_filename(Path(rom).name).title.casefold())}
    targets = defaultdict(list)
    for rom, digest in target_hashes.items():
        targets[digest].append(rom)
    associations = {rom: targets[digest][0] for rom, digest in source_hashes.items() if len(targets[digest]) == 1}
    progress(f'Unique verified ROM associations: {len(associations)}/{len(source_roms)}')
    progress('3/4 Associate media using source XML or exact source-ROM stems')
    explicit = _xml_media(source)
    source_media, target_media = _scan(source), _scan(target)
    by_stem = defaultdict(set)
    for rom in source_roms:
        by_stem[Path(rom).stem.casefold()].add(rom)
    rows = []
    for relative, item in sorted(source_media.items()):
        row = {'source_media': relative, 'action': 'review'}
        rows.append(row)
        owners = explicit.get(relative, set())
        if not owners:
            base, suffix_field = _base(Path(relative).stem)
            field = suffix_field or next((FOLDER_FIELDS[p.casefold()] for p in Path(relative).parts[:-1]
                                          if p.casefold() in FOLDER_FIELDS), None)
            if not field:
                field = 'manual' if Path(relative).suffix.casefold() == '.pdf' else None
            owners = {(rom, field) for rom in by_stem[base.casefold()] if field}
        if len(owners) != 1:
            row['reason'] = 'No unique source ROM/media-type association'
            continue
        rom, field = next(iter(owners))
        row.update(source_rom=rom, field=field)
        if rom not in associations:
            peers = targets.get(source_hashes.get(rom), [])
            row['reason'] = 'Multiple target ROMs have the same payload' if len(peers) > 1 else 'No verified identical target payload'
            row['target_candidates'] = peers
            continue
        peer = associations[rom]
        destination = _destination_name(peer, field, Path(relative).suffix)
        row.update(target_rom=peer, destination=destination, payload_sha256=source_hashes[rom])
        peer_names = {Path(peer).stem.casefold(), parse_filename(Path(peer).name).title.casefold()}
        if relative in target_media and _filename_kept(relative, peer_names):
            row.update(action='already_named', reason='Existing target media name already matches a live ROM stem/title')
            continue
        item = _hash(source, item)
        row.update(sha256=item.sha256, origin='source', signature=list(item.signature), size=item.size)
        if relative in target_media:
            local = _hash(target, target_media[relative])
            if local.sha256 != item.sha256:
                row['reason'] = 'Already-copied target media differs from source; preserved for review'
                continue
            row.update(origin='target', signature=list(local.signature))
        if destination in target_media:
            canonical = _hash(target, target_media[destination])
            if canonical.sha256 == item.sha256:
                row.update(action='already_present', reason='Canonical target media already contains these bytes')
            else:
                row['reason'] = 'Canonical target filename contains different media; no overwrite'
            continue
        try:
            _destination(target, destination)
        except (ValueError, FileExistsError) as exc:
            row['reason'] = str(exc)
            continue
        row.update(action='copy', reason='Verified ROM identity; create NAS-stem media copy')
    # Different media must not compete for a single canonical name, including
    # when several source ROM names point to one identical target payload.
    claims = defaultdict(list)
    for row in rows:
        if row['action'] == 'copy':
            claims[row['destination'].casefold()].append(row)
    for group in claims.values():
        if len({row['sha256'] for row in group}) > 1:
            for row in group:
                row.update(action='review', reason='Different source assets compete for this canonical destination')
        else:
            for row in group[1:]:
                row.update(action='duplicate_proposal', reason='Identical bytes already proposed for this destination')
    originals = {row['source_media'] for row in rows if row['action'] in ('copy', 'already_present', 'duplicate_proposal')}
    remaining = [relative for relative in target_media
                 if not _filename_kept(relative, target_names) and relative not in originals]
    report = {'mode': 'verified-cartridge-media-mapping-v1', 'system': system,
              'source': str(source), 'target': str(target), 'status': 'preview',
              'verified_rom_associations': associations, 'source_rom_errors': source_errors,
              'target_rom_errors': target_errors, 'media': rows,
              'remaining_target_orphan_candidates': sorted(remaining), 'copied': []}
    counts = Counter(row['action'] for row in rows)
    report['counts'] = dict(counts)
    progress(f"Media: {counts['copy']} proposed copies; {counts['already_named'] + counts['already_present']} already associated; "
             f"{counts['review']} need review; {counts['duplicate_proposal']} duplicate proposals")
    progress(f'Remaining target orphan candidates needing review: {len(remaining)}')
    if detail:
        for row in rows:
            progress(f"  {row['action'].upper()} {row['source_media']} -> {row.get('destination', '?')}: {row['reason']}")
        for relative in remaining:
            progress(f'  UNRESOLVED TARGET {relative}')
    progress('4/4 ' + ('Revalidate and copy selected media; no deletions or XML writes' if execute else
                       'Preview complete; add --execute to create mapped copies'))
    if execute:
        actions = [row for row in rows if row['action'] == 'copy']
        # Verify every selected ROM association again before publishing any media.
        for rom, peer in sorted({(row['source_rom'], row['target_rom']) for row in actions}):
            if _payload_hash(source, source_roms[rom], extensions) != source_hashes[rom] or \
                    _payload_hash(target, target_roms[peer], extensions) != target_hashes[peer]:
                raise ValueError('ROM payload changed before media mapping execution')
        for row in actions:
            origin = source if row['origin'] == 'source' else target
            _unchanged(origin, MetadataFile(row['source_media'], row['size'], tuple(row['signature']), row['sha256']))
            _destination(target, row['destination'])
        report['status'] = 'applying'
        try:
            for row in actions:
                origin = source if row['origin'] == 'source' else target
                item = MetadataFile(row['source_media'], row['size'], tuple(row['signature']), row['sha256'])
                _copy_missing(origin, target, item, destination_relative=row['destination'])
                report['copied'].append(row['destination'])
                progress(f"  COPIED {row['source_media']} -> {row['destination']}")
            report['status'] = 'complete'
        except BaseException as exc:
            report.update(status='failed', failure=str(exc))
            if report_path:
                _save_report(report_path, report)
            raise
    if report_path:
        _save_report(report_path, report)
        progress(f'Saved mapping report: {report_path}')
    return report
