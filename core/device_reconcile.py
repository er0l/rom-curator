"""GBA bootstrap reconciliation: verified incoming metadata/media, no removals.

The first delivery deliberately imports missing NAS values only. It does not
establish an acknowledged sync baseline or overwrite device frontend files.
"""

from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
import math
import os
from pathlib import Path
import tempfile
from time import monotonic
import xml.etree.ElementTree as ET
import zipfile
import zlib

from core.dates import release_year
from core.gamelist import write_gamelist
from core.media import MEDIA_FOLDERS, MediaIndex, MediaState, inspect_media, path_key, read_gamelist, safe_path, valid_media
from core.media_download import detect_format
from core.payload_cache import PayloadHashCache, default_cache_path

TEXT_FIELDS = ('name', 'desc', 'developer', 'publisher', 'genre', 'releasedate', 'rating', 'players')
MEDIA_FIELDS = ('image', 'thumbnail', 'marquee', 'video', 'manual', 'screenshot', 'fanart')
PERSONAL_FIELDS = ('favorite', 'playcount', 'lastplayed')
MAX_ROM_BYTES = 64 * 1024 * 1024
MAX_MEDIA_BYTES = 256 * 1024 * 1024


def signature(path: Path) -> list[int]:
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino]


def digest(path: Path) -> str:
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


@contextmanager
def rom_payload(path: Path):
    if path.suffix.lower() == '.zip':
        # One bounded sequential read avoids repeated network seeks while
        # decompressing ZIP members from a NAS mount.
        with path.open('rb') as source:
            contents = source.read(MAX_ROM_BYTES + 1024 * 1024 + 1)
        if len(contents) > MAX_ROM_BYTES + 1024 * 1024:
            raise ValueError('Compressed GBA archive exceeds its bounded read limit')
        archive_source = io.BytesIO(contents)
        with zipfile.ZipFile(archive_source) as archive:
            members = [m for m in archive.infolist() if not m.is_dir() and Path(m.filename).suffix.lower() == '.gba']
            if len(members) != 1 or members[0].file_size > MAX_ROM_BYTES:
                raise ValueError('ZIP must contain exactly one bounded GBA payload')
            with archive.open(members[0]) as handle:
                yield handle
    elif path.suffix.lower() == '.gba':
        with path.open('rb') as handle:
            yield handle
    else:
        raise ValueError('Only .gba and single-GBA .zip representations are supported')


def rom_digest(path: Path) -> str:
    before = signature(path)
    total = 0
    result = hashlib.sha256()
    try:
        with rom_payload(path) as handle:
            while chunk := handle.read(1024 * 1024):
                total += len(chunk)
                if total > MAX_ROM_BYTES:
                    raise ValueError('GBA payload exceeds the size limit')
                result.update(chunk)
    except (zlib.error, zipfile.BadZipFile, EOFError, RuntimeError, NotImplementedError) as exc:
        raise ValueError(f'Cannot read ROM payload {path}: {exc}') from exc
    if not total or before != signature(path):
        raise ValueError('ROM is empty or changed while checking its identity')
    return result.hexdigest()


def device_path(root: Path, value: str, alias: str) -> Path:
    """Accept local paths plus the standard device-side absolute ROM root."""
    prefix = f'/storage/roms/{alias}/'
    if value.startswith(prefix):
        value = value[len(prefix):]
    return safe_path(root, path_key(value, root))


def normalize_text(field: str, value: str) -> str:
    value = value.strip()
    if field == 'releasedate' and value:
        if release_year(value) is None or len(value) != 15:
            raise ValueError('Invalid EmulationStation release date')
    if field == 'rating' and value:
        rating = float(value)
        if not math.isfinite(rating) or not 0 <= rating <= 1:
            raise ValueError('Rating must be between zero and one')
    return value


def equivalent_text(field: str, left: str, right: str) -> bool:
    """Ignore presentation-only differences without changing stored values."""
    if field == 'rating':
        try:
            a, b = Decimal(left), Decimal(right)
            return a.is_finite() and b.is_finite() and a == b
        except InvalidOperation:
            return False
    return ' '.join(left.split()) == ' '.join(right.split())


def plan_gba(nas: Path, device: Path, aliases: list[str], *, progress=print,
             payload_cache: PayloadHashCache | None = None,
             associations: dict[str, str] | None = None,
             skip_fields: dict[str, list[str]] | None = None) -> tuple[dict, ET.Element, ET.Element]:
    """Build an incoming-only plan without changing files or the inventory DB."""
    roots = [safe_path(device, alias) for alias in aliases if safe_path(device, alias).is_dir()]
    if len(roots) != 1:
        raise ValueError('Exactly one existing GBA device alias must be selected')
    source = roots[0]
    nas_xml = safe_path(nas, 'gamelist.xml')
    device_xml = safe_path(source, 'gamelist.xml')
    if not nas_xml.is_file() or not device_xml.is_file():
        raise ValueError('Both GBA folders must have an existing gamelist.xml')
    xml_digests = [digest(nas_xml), digest(device_xml)]
    original = read_gamelist(nas_xml)
    staged = deepcopy(original)
    nas_groups = {}
    for game in staged.findall('game'):
        value = game.findtext('path')
        if value:
            nas_groups.setdefault(path_key(value, nas), []).append(game)
    nas_entries = {key: games[0] for key, games in nas_groups.items() if len(games) == 1}
    device_root = read_gamelist(device_xml)
    # Validate duplicate ownership after translating absolute device paths.
    device_entries = {}
    for game in device_root.findall('game'):
        value = game.findtext('path')
        if not value:
            continue
        rom = device_path(source, value, source.name)
        key = rom.relative_to(source).as_posix()
        if key in device_entries:
            raise ValueError(f'Duplicate device game path: {value}')
        device_entries[key] = game
    plan = {'version': 1, 'mode': 'gba-bootstrap-import', 'created_at': datetime.now(timezone.utc).isoformat(),
            'nas_root': str(nas), 'device_root': str(source), 'xml_digests': xml_digests,
            'matched': [], 'fills': [], 'media': [], 'conflicts': [], 'unmatched': [],
            'personal': [], 'retained_media': [], 'formatting_equivalent': [], 'skipped_fields': [],
            'errors': [], 'counts': {}}
    if skip_fields is None:
        skip_fields = {}
    if not isinstance(skip_fields, dict):
        raise ValueError('Reconciliation skip_fields must map device paths to text field lists')
    exclusions = {}
    for key, fields in skip_fields.items():
        if not isinstance(key, str) or not key or not isinstance(fields, list):
            raise ValueError('skip_fields requires a nonempty device path and a list of text fields')
        key = path_key(key)
        safe_path(source, key)
        if key in exclusions or any(not isinstance(f, str) or f not in TEXT_FIELDS for f in fields):
            raise ValueError(f'Invalid or duplicate skip_fields entry: {key}')
        exclusions[key] = fields
    for key, games in nas_groups.items():
        if len(games) > 1:
            plan['conflicts'].append({'game': key, 'field': 'NAS XML', 'reason': 'duplicate NAS entries preserved; association excluded'})
    index = MediaIndex(nas)
    live = {}
    stems = Counter()
    for key in nas_entries:
        path = safe_path(nas, key)
        if path.is_file() and path.suffix.lower() in ('.zip', '.gba') and not any(p in MEDIA_FOLDERS for p in path.relative_to(nas).parts[:-1]):
            live[key] = path
            stems[path.stem.casefold()] += 1
    by_stem = {}
    for key, path in live.items():
        by_stem.setdefault((path.parent.relative_to(nas).as_posix(), path.stem), []).append(key)
    if associations is None:
        associations = {}
    if not isinstance(associations, dict):
        raise ValueError('Reconciliation associations must map device paths to NAS paths')
    reviewed = {}
    for source_key, target_key in associations.items():
        if not isinstance(source_key, str) or not isinstance(target_key, str) or not source_key or not target_key:
            raise ValueError('Reconciliation association paths must be nonempty strings')
        source_key, target_key = path_key(source_key), path_key(target_key)
        safe_path(source, source_key)
        safe_path(nas, target_key)
        if source_key in reviewed:
            raise ValueError(f'Duplicate normalized association: {source_key}')
        if source_key in device_entries and target_key not in live:
            raise ValueError(f'Association target is not a unique live NAS ROM: {target_key}')
        reviewed[source_key] = target_key
    plan['associations'] = reviewed
    plan['inactive_associations'] = [k for k in reviewed if k not in device_entries]
    # Unlisted and duplicate-XML ROMs also own media; never borrow their assets.
    stems.clear()
    for directory, subdirs, filenames in os.walk(nas, followlinks=False):
        subdirs[:] = [s for s in subdirs if s not in MEDIA_FOLDERS and not s.startswith('.')
                      and not (Path(directory) / s).is_symlink()]
        for filename in filenames:
            path = Path(directory) / filename
            if not path.is_symlink() and path.suffix.lower() in ('.zip', '.gba'):
                stems[path.stem.casefold()] += 1
    def candidate_keys(key):
        if key in reviewed:
            return [reviewed[key]]
        return [key] if key in live else by_stem.get((Path(key).parent.as_posix(), Path(key).stem), [])
    claims = Counter(c[0] for key in device_entries if len(c := candidate_keys(key)) == 1)
    hash_cache = {}
    def payload_digest(path: Path) -> str:
        return payload_cache.digest(path, rom_digest) if payload_cache else rom_digest(path)
    last_update = monotonic()
    for number, (key, game) in enumerate(device_entries.items(), 1):
        if number == 1 or number % 25 == 0 or monotonic() - last_update >= 3:
            progress(f'GBA: verifying ROM payloads {number}/{len(device_entries)}', flush=True)
            last_update = monotonic()
        source_rom = device_path(source, key, source.name)
        if not source_rom.is_file():
            plan['unmatched'].append({'game': key, 'reason': 'device ROM missing; no deletion inferred'})
            continue
        candidates = candidate_keys(key)
        if len(candidates) != 1 or claims[candidates[0]] != 1:
            plan['unmatched'].append({'game': key, 'reason': 'no unique exact path/stem NAS association'})
            continue
        target_key = candidates[0]
        target_rom = live[target_key]
        try:
            try:
                source_sig, target_sig = signature(source_rom), signature(target_rom)
                source_hash = payload_digest(source_rom)
                if target_key not in hash_cache:
                    hash_cache[target_key] = payload_digest(target_rom)
            except (ValueError, OSError) as exc:
                # Identity is unverified: skip before staging any of this game's data.
                plan['errors'].append({'game': key, 'field': 'ROM', 'reason': str(exc),
                                       'device_path': str(source_rom), 'nas_path': str(target_rom)})
                progress(f'Skipping ROM verification for {key}: {exc}', flush=True)
                continue
            target_hash = hash_cache[target_key]
            if source_hash != target_hash:
                plan['conflicts'].append({'game': key, 'field': 'ROM', 'reason': 'GBA payload differs; metadata not imported'})
                continue
            target = nas_entries[target_key]
            match = {'game': key, 'nas_game': target_key, 'payload_sha256': source_hash,
                     'source_signature': source_sig, 'target_signature': target_sig,
                     'association': 'profile' if key in reviewed else 'filename'}
            plan['matched'].append(match)
            for field in TEXT_FIELDS:
                if field in exclusions.get(key, []):
                    value = (game.findtext(field) or '').strip()
                    if value:
                        plan['skipped_fields'].append({'game': key, 'field': field, 'device': value,
                                                       'reason': 'reviewed profile exclusion'})
                    continue
                try:
                    value = normalize_text(field, game.findtext(field) or '')
                except ValueError as exc:
                    plan['errors'].append({'game': key, 'field': field, 'reason': str(exc)})
                    continue
                old = (target.findtext(field) or '').strip()
                if value and not old:
                    plan['fills'].append({'game': key, 'nas_game': target_key, 'field': field, 'value': value})
                    element = target.find(field)
                    if element is None:
                        element = ET.SubElement(target, field)
                    element.text = value
                elif value and old and value != old:
                    category = 'formatting_equivalent' if equivalent_text(field, old, value) else 'conflicts'
                    plan[category].append({'game': key, 'field': field, 'nas': old, 'device': value})
            for field in PERSONAL_FIELDS:
                value = (game.findtext(field) or '').strip()
                if value and value != (target.findtext(field) or '').strip():
                    plan['personal'].append({'game': key, 'field': field, 'device': value})
            for field in MEDIA_FIELDS:
                value = (game.findtext(field) or '').strip()
                if not value:
                    continue
                asset = device_path(source, value, source.name)
                if not asset.is_file() or not valid_media(asset, field):
                    plan['errors'].append({'game': key, 'field': field, 'reason': 'missing/invalid device media'})
                    continue
                state = inspect_media(index, target_rom.stem, target_rom.stem, field,
                                      parent='' if target_rom.parent == nas else target_rom.parent.relative_to(nas).as_posix(),
                                      existing=target.findtext(field), allow_title=False,
                                      allow_recursive=stems[target_rom.stem.casefold()] == 1)
                if stems[target_rom.stem.casefold()] > 1 and not target.findtext(field):
                    state = MediaState('ambiguous')
                if state.status in ('invalid', 'ambiguous'):
                    plan['conflicts'].append({'game': key, 'field': field, 'reason': f'{state.status} NAS media retained'})
                    continue
                asset_sig = signature(asset)
                if asset_sig[0] > MAX_MEDIA_BYTES:
                    plan['errors'].append({'game': key, 'field': field, 'reason': 'device media exceeds 256 MiB import limit'})
                    continue
                if state.status == 'linked':
                    nas_asset = safe_path(nas, state.path)
                    nas_size = nas_asset.stat().st_size
                    plan['retained_media'].append({'game': key, 'field': field, 'nas': state.path,
                        'device': asset.relative_to(source).as_posix(), 'nas_size': nas_size,
                        'device_size': asset_sig[0], 'content_comparison': 'deferred'})
                    if asset_sig[0] != nas_size:
                        plan['conflicts'].append({'game': key, 'field': field, 'reason': 'NAS and device media sizes differ; NAS retained'})
                    continue
                if state.status == 'unlinked':
                    relative = state.path
                    action = {'game': key, 'nas_game': target_key, 'field': field, 'action': 'link-existing', 'path': relative}
                else:
                    with asset.open('rb') as handle:
                        extension = detect_format(handle.read(512), field)
                    folder = 'videos' if field == 'video' else 'manuals' if field == 'manual' else 'images'
                    relative = (Path(folder) / target_rom.parent.relative_to(nas) / (target_rom.stem + '-' + field + extension)).as_posix()
                    destination = safe_path(nas, relative)
                    # Never replace a file, including a concurrent/invalid existing destination.
                    if destination.exists():
                        plan['conflicts'].append({'game': key, 'field': field, 'reason': 'import destination already exists; retained'})
                        continue
                    action = {'game': key, 'nas_game': target_key, 'field': field, 'action': 'copy', 'path': relative,
                              'source': asset.relative_to(source).as_posix(), 'sha256': digest(asset), 'signature': asset_sig}
                    if asset_sig != signature(asset):
                        raise ValueError('Device media changed while planning')
                plan['media'].append(action)
                element = target.find(field)
                if element is None:
                    element = ET.SubElement(target, field)
                element.text = './' + str(relative).removeprefix('./')
        except (ValueError, OSError, zipfile.BadZipFile, RuntimeError) as exc:
            # A partially planned game must not be applied after a validation error.
            raise ValueError(f'Cannot safely reconcile {key}: {exc}') from exc
    if xml_digests != [digest(nas_xml), digest(device_xml)]:
        raise ValueError('Gamelist changed during inspection; rerun the preview')
    plan['counts'] = {key: len(plan[key]) for key in ('matched', 'fills', 'media', 'conflicts', 'unmatched', 'personal', 'retained_media', 'formatting_equivalent', 'skipped_fields', 'errors')}
    if payload_cache:
        plan['hash_cache'] = payload_cache.summary()
    return plan, original, staged


def apply_plan(plan: dict, original: ET.Element, staged: ET.Element) -> bool:
    """Revalidate observations, publish media without clobbering, then save XML."""
    nas, source = Path(plan['nas_root']), Path(plan['device_root'])
    if plan['xml_digests'] != [digest(safe_path(nas, 'gamelist.xml')), digest(safe_path(source, 'gamelist.xml'))]:
        raise ValueError('Gamelist changed after planning; no import performed')
    for row in plan['matched']:
        if row['source_signature'] != signature(safe_path(source, row['game'])) or row['target_signature'] != signature(safe_path(nas, row['nas_game'])):
            raise ValueError('ROM changed after identity verification; no import performed')
    for row in plan['media']:
        if row['action'] == 'copy':
            path = safe_path(source, row['source'])
            if signature(path) != row['signature'] or digest(path) != row['sha256']:
                raise ValueError('Source media changed after planning; no import performed')
    plan['published_media'] = []
    for row in plan['media']:
        destination = safe_path(nas, row['path'])
        if row['action'] == 'link-existing':
            if not valid_media(destination, row['field']):
                raise ValueError('NAS media changed before linking')
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix='.reconcile-', suffix='.part', dir=destination.parent)
        try:
            fingerprint = hashlib.sha256()
            with os.fdopen(fd, 'wb') as output, safe_path(source, row['source']).open('rb') as handle:
                while chunk := handle.read(1024 * 1024):
                    fingerprint.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            if fingerprint.hexdigest() != row['sha256']:
                raise ValueError('Source media changed while copying')
            os.chmod(temporary, 0o644)
            os.link(temporary, destination)
            plan['published_media'].append(row['path'])
        finally:
            Path(temporary).unlink(missing_ok=True)
    return write_gamelist(safe_path(nas, 'gamelist.xml'), staged, expected=original)


def run_reconciliation(config: dict, name: str, systems: list[str] | None, *, dest: str | None,
                       execute: bool = False, report: str | None = None,
                       rehash: bool = False, no_hash_cache: bool = False) -> bool:
    from core.workflows import configured, definitions
    from core.profiles import load_profiles, selected_systems, validate_profile
    config = configured(config)
    mappings, layouts = definitions(config)
    profiles = load_profiles(config['paths']['profiles'])
    if name not in profiles:
        raise ValueError('Unknown device profile')
    profile = profiles[name]
    reconciliation = profile.get('reconciliation') or {}
    if not isinstance(reconciliation, dict):
        raise ValueError('Profile reconciliation settings must be a mapping')
    associations = reconciliation.get('associations') or {}
    if not isinstance(associations, dict):
        raise ValueError('Profile reconciliation.associations must be a mapping by system')
    skip_fields = reconciliation.get('skip_fields') or {}
    if not isinstance(skip_fields, dict):
        raise ValueError('Profile reconciliation.skip_fields must be a mapping by system')
    errors = [issue.message for issue in validate_profile(profile, mappings, layouts) if issue.level == 'error']
    if errors:
        raise ValueError('; '.join(errors))
    if systems != ['gba']:
        raise ValueError('Bootstrap reconciliation currently requires --systems gba')
    if 'gba' not in selected_systems(profile, mappings):
        raise ValueError('GBA must be included and not excluded in the device profile')
    value = dest or (profile.get('rsync') or {}).get('dest')
    if not value or ':' in value:
        raise ValueError('Bootstrap reconciliation requires a local mounted device ROM root via --dest')
    device = Path(value).expanduser().absolute()
    root = Path(config['paths']['roms'])
    device = safe_path(Path(device.anchor), device.relative_to(device.anchor).as_posix())
    root = safe_path(Path(root.anchor), root.relative_to(root.anchor).as_posix())
    if not device.is_dir() or not root.is_dir():
        raise ValueError('Device or NAS ROM root is unavailable')
    if device.is_relative_to(root) or root.is_relative_to(device):
        raise ValueError('Device and NAS roots must be separate')
    nas = safe_path(root, str(mappings['gba']['nas']))
    print('GBA bootstrap reconciliation: ' + ('EXECUTE' if execute else 'PREVIEW'), flush=True)
    print('Incoming missing metadata/media only. Device writes and deletion inference are disabled.', flush=True)
    output = Path(report).expanduser().absolute() if report else None
    if output and (output.resolve().is_relative_to(root.resolve()) or output.resolve().is_relative_to(device.resolve())):
        raise ValueError('--reconcile-report must be outside NAS/device ROM roots')
    if execute and output is None:
        output = Path(config['paths']['reports']) / ('device-reconcile-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
    if output and output.exists():
        raise ValueError('Report already exists; select a new path')
    cache_path = None if no_hash_cache else Path(config['paths'].get('payload_hash_cache', default_cache_path()))
    if cache_path is not None:
        cache_path = cache_path.expanduser().absolute()
        if cache_path.resolve().is_relative_to(root.resolve()) or cache_path.resolve().is_relative_to(device.resolve()):
            raise ValueError('Payload hash cache must be outside NAS/device ROM roots')
    print(f"Hash cache: {cache_path or 'disabled'}" + (' (forced rehash)' if rehash else ''), flush=True)
    with PayloadHashCache(cache_path, rehash=rehash) as payload_cache:
        plan, original, staged = plan_gba(nas, device, layouts[profile['target']].get('gba', []),
                                          payload_cache=payload_cache, associations=associations.get('gba'),
                                          skip_fields=skip_fields.get('gba'))
    stats = plan['hash_cache']
    print(f"Payload hashes: {stats['hits']} reused; {stats['hashed']} freshly calculated", flush=True)
    if plan['associations']:
        associated = sum(row['association'] == 'profile' for row in plan['matched'])
        print(f"Reviewed filename associations: {associated} matched; "
              f"{len(plan['inactive_associations'])} inactive", flush=True)
    plan['profile'] = name
    plan['status'] = 'preview'
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as handle:
            json.dump(plan, handle, indent=2)
    try:
        if execute:
            plan['status'] = 'applying'
            plan['xml_changed'] = apply_plan(plan, original, staged)
            plan['status'] = 'complete'
    except Exception as exc:
        plan['status'] = 'failed'
        plan['failure'] = str(exc)
        raise
    finally:
        if output:
            fd, temporary = tempfile.mkstemp(prefix='.reconcile-report-', dir=output.parent)
            try:
                with os.fdopen(fd, 'w') as handle:
                    json.dump(plan, handle, indent=2)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, output)
            finally:
                Path(temporary).unlink(missing_ok=True)
            print(f'Saved reconciliation report: {output}', flush=True)
    print('GBA: ' + ', '.join(f'{k}={v}' for k, v in plan['counts'].items()), flush=True)
    fields = Counter(row['field'] for row in plan['fills'])
    print(('Imported' if execute else 'Proposed') + ' text fields: ' +
          (', '.join(f'{key}={value}' for key, value in sorted(fields.items())) or 'none'), flush=True)
    print(('Imported/linked' if execute else 'Proposed') + ' media: ' +
          (', '.join(f'{key}={value}' for key, value in sorted(Counter(row['field'] for row in plan['media']).items())) or 'none'), flush=True)
    print('Conflicts and personal fields were preserved for review; no sync baseline or deletion decisions were created.', flush=True)
    return True
