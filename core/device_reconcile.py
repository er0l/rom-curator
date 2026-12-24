"""Incoming system reconciliation: verified missing metadata/media, no removals.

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
from core.rom_identity import game_digest, observation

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


@contextmanager
def _trace_game(plan: dict, system: str, game: str, number: int, total: int, *,
                verbose: bool, progress):
    """Print bounded action descriptions; long scraped text stays in the report."""
    if not verbose:
        yield
        return
    categories = ('matched', 'fills', 'media', 'conflicts', 'unmatched', 'errors',
                  'personal', 'retained_media', 'formatting_equivalent', 'skipped_fields')
    starts = {category: len(plan[category]) for category in categories}
    progress(f'{system}: CHECK {number}/{total} {game}', flush=True)
    try:
        yield
    finally:
        for category in categories:
            for row in plan[category][starts[category]:]:
                field = row.get('field', 'ROM')
                if category == 'matched':
                    message = f"MATCH -> {row['nas_game']}"
                elif category == 'fills':
                    message = f'PLAN FILL {field}'
                elif category == 'media':
                    if row['action'] == 'copy':
                        message = f"PLAN COPY {field}: {row['source']} -> {row['path']}"
                    else:
                        message = f"PLAN LINK {field}: {row['path']}"
                elif category == 'conflicts':
                    message = f"KEEP conflict {field}: {row.get('reason', 'existing NAS value differs; retained')}"
                elif category == 'unmatched':
                    message = f"SKIP ROM: {row['reason']}"
                elif category == 'errors':
                    message = f"ERROR {field}: {row['reason']}"
                elif category == 'personal':
                    message = f'KEEP personal {field}: device value not imported'
                elif category == 'retained_media':
                    message = f"KEEP {field}: {row['nas']}"
                elif category == 'formatting_equivalent':
                    message = f'KEEP equivalent {field}'
                else:
                    message = f'SKIP {field}: reviewed profile exclusion'
                progress(f'  {message}', flush=True)
        if len(plan['matched']) > starts['matched'] and all(
                len(plan[key]) == starts[key] for key in ('fills', 'media')):
            progress('  No metadata/media changes planned for this game', flush=True)


def plan_system(nas: Path, device: Path, aliases: list[str], *, system: str,
                folder_based: bool = False, progress=print, verbose: bool = False,
                payload_cache: PayloadHashCache | None = None,
                associations: dict[str, str] | None = None,
                skip_fields: dict[str, list[str]] | None = None) -> tuple[dict, ET.Element, ET.Element]:
    """Build an incoming-only plan without changing files or the inventory DB."""
    roots = list(dict.fromkeys(safe_path(device, alias) for alias in aliases if safe_path(device, alias).is_dir()))
    if not roots:
        raise ValueError(f'{system}: no mapped device folder is present')
    # Keep legacy single-folder reports compatible with saved GBA reviews.
    source = roots[0] if len(roots) == 1 else device
    nas_xml = safe_path(nas, 'gamelist.xml')
    device_xmls = [safe_path(root, 'gamelist.xml') for root in roots]
    if not nas_xml.is_file() or any(not xml.is_file() for xml in device_xmls):
        raise ValueError(f'{system}: NAS and each selected device folder must have an existing gamelist.xml')
    xml_digests = [digest(nas_xml), *(digest(xml) for xml in device_xmls)]
    try:
        original = read_gamelist(nas_xml)
        device_lists = [read_gamelist(xml) for xml in device_xmls]
    except ET.ParseError as exc:
        raise ValueError(f'{system}: malformed gamelist XML: {exc}') from exc
    staged = deepcopy(original)
    nas_groups = {}
    for game in staged.findall('game'):
        value = game.findtext('path')
        if value:
            nas_groups.setdefault(path_key(value, nas), []).append(game)
    nas_entries = {key: games[0] for key, games in nas_groups.items() if len(games) == 1}
    # Multiple aliases are compared together; competing claims stay unmatched.
    device_entries, entry_roots, local_keys = {}, {}, {}
    for entry_root, device_root in zip(roots, device_lists):
        for game in device_root.findall('game'):
            value = game.findtext('path')
            if not value:
                continue
            rom = device_path(entry_root, value, entry_root.relative_to(device).as_posix())
            key = rom.relative_to(source).as_posix()
            if key in device_entries:
                raise ValueError(f'Duplicate device game path: {value}')
            device_entries[key] = game
            entry_roots[key] = entry_root
            local_keys[key] = rom.relative_to(entry_root).as_posix()
    plan = {'version': 1, 'mode': 'gba-bootstrap-import' if system == 'gba' and len(roots) == 1 else 'system-bootstrap-import', 'system': system, 'created_at': datetime.now(timezone.utc).isoformat(),
            'nas_root': str(nas), 'device_root': str(source), 'xml_digests': xml_digests,
            'device_gamelists': [str(xml.relative_to(source)) for xml in device_xmls],
            'identity': 'gba-payload-sha256-v1' if system == 'gba' else 'rom-file-or-tree-sha256-v1',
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
    def game_stem(path):
        return path.name if path.is_dir() else path.stem

    def is_game(path):
        relative = path.relative_to(nas)
        if not relative.parts or any(p in MEDIA_FOLDERS or p.startswith('.') for p in relative.parts):
            return False
        if system == 'gba':
            return path.is_file() and path.suffix.lower() in ('.zip', '.gba')
        return path.is_file() or (folder_based and path.is_dir())
    live = {}
    stems = Counter()
    for key in nas_entries:
        path = safe_path(nas, key)
        if is_game(path):
            live[key] = path
            stems[game_stem(path).casefold()] += 1
    by_stem = {}
    for key, path in live.items():
        by_stem.setdefault((path.parent.relative_to(nas).as_posix(), game_stem(path)), []).append(key)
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
    game_directories = {safe_path(nas, key) for key in nas_groups if safe_path(nas, key).is_dir()}
    for directory, subdirs, filenames in os.walk(nas, followlinks=False):
        subdirs[:] = [s for s in subdirs if s not in MEDIA_FOLDERS and not s.startswith('.')
                      and not (Path(directory) / s).is_symlink()]
        if folder_based:
            for name in subdirs:
                stems[name.casefold()] += 1
            # Payload files within an XML directory game belong to that game,
            # rather than competing with it for media of the same stem.
            subdirs[:] = [name for name in subdirs if Path(directory) / name not in game_directories]
        for filename in filenames:
            path = Path(directory) / filename
            if not path.is_symlink() and (system != 'gba' or path.suffix.lower() in ('.zip', '.gba')):
                stems[path.stem.casefold()] += 1
    def candidate_keys(key):
        if key in reviewed:
            return [reviewed[key]]
        local = local_keys[key]
        stem = game_stem(safe_path(source, key))
        return [local] if local in live else by_stem.get((Path(local).parent.as_posix(), stem), [])
    claims = Counter(c[0] for key in device_entries if len(c := candidate_keys(key)) == 1)
    hash_cache = {}
    def payload_digest(path: Path, root: Path) -> str:
        if system == 'gba':
            return payload_cache.digest(path, rom_digest) if payload_cache else rom_digest(path)
        return game_digest(path, root, cache=payload_cache, progress=progress)
    def observed(path: Path, root: Path):
        return signature(path) if system == 'gba' else observation(path, root)
    last_update = monotonic()
    for number, (key, game) in enumerate(device_entries.items(), 1):
        if number == 1 or number % 25 == 0 or monotonic() - last_update >= 3:
            progress(f'{system}: verifying ROM payloads {number}/{len(device_entries)}', flush=True)
            last_update = monotonic()
        with _trace_game(plan, system, key, number, len(device_entries), verbose=verbose, progress=progress):
            entry_root = entry_roots[key]
            source_rom = safe_path(source, key)
            if not (source_rom.is_file() or (folder_based and source_rom.is_dir())):
                plan['unmatched'].append({'game': key, 'reason': 'device ROM missing; no deletion inferred'})
                continue
            candidates = candidate_keys(key)
            if len(candidates) != 1 or claims[candidates[0]] != 1:
                plan['unmatched'].append({'game': key, 'reason': 'no unique exact path/stem NAS association'})
                continue
            target_key = candidates[0]
            target_rom = live[target_key]
            target_stem = game_stem(target_rom)
            try:
                try:
                    source_sig, target_sig = observed(source_rom, entry_root), observed(target_rom, nas)
                    source_hash = payload_digest(source_rom, entry_root)
                    if target_key not in hash_cache:
                        hash_cache[target_key] = payload_digest(target_rom, nas)
                except (ValueError, OSError) as exc:
                    # Identity is unverified: skip before staging any of this game's data.
                    plan['errors'].append({'game': key, 'field': 'ROM', 'reason': str(exc),
                                           'device_path': str(source_rom), 'nas_path': str(target_rom)})
                    progress(f'Skipping ROM verification for {key}: {exc}', flush=True)
                    continue
                target_hash = hash_cache[target_key]
                if source_hash != target_hash:
                    plan['conflicts'].append({'game': key, 'field': 'ROM', 'reason': 'ROM identity differs; metadata not imported'})
                    continue
                target = nas_entries[target_key]
                match = {'game': key, 'nas_game': target_key, 'payload_sha256': source_hash,
                         'source_signature': source_sig, 'target_signature': target_sig,
                         'source_system_root': str(entry_root.relative_to(source)),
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
                    asset = device_path(entry_root, value, entry_root.relative_to(device).as_posix())
                    if not asset.is_file() or not valid_media(asset, field):
                        plan['errors'].append({'game': key, 'field': field, 'reason': 'missing/invalid device media'})
                        continue
                    state = inspect_media(index, target_stem, target_stem, field,
                                          parent='' if target_rom.parent == nas else target_rom.parent.relative_to(nas).as_posix(),
                                          existing=target.findtext(field), allow_title=False,
                                          allow_recursive=stems[target_stem.casefold()] == 1)
                    if stems[target_stem.casefold()] > 1 and not target.findtext(field):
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
                        relative = (Path(folder) / target_rom.parent.relative_to(nas) / (target_stem + '-' + field + extension)).as_posix()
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
    if xml_digests != [digest(nas_xml), *(digest(xml) for xml in device_xmls)]:
        raise ValueError('Gamelist changed during inspection; rerun the preview')
    plan['counts'] = {key: len(plan[key]) for key in ('matched', 'fills', 'media', 'conflicts', 'unmatched', 'personal', 'retained_media', 'formatting_equivalent', 'skipped_fields', 'errors')}
    if payload_cache:
        plan['hash_cache'] = payload_cache.summary()
    return plan, original, staged


def plan_gba(nas: Path, device: Path, aliases: list[str], **kwargs):
    """Compatibility wrapper for saved GBA workflows and payload verification."""
    return plan_system(nas, device, aliases, system='gba', **kwargs)


def _xml_digests(plan: dict) -> list[str]:
    nas, source = Path(plan['nas_root']), Path(plan['device_root'])
    return [digest(safe_path(nas, 'gamelist.xml')),
            *(digest(safe_path(source, value)) for value in plan.get('device_gamelists', ['gamelist.xml']))]


def _rom_observation(plan: dict, path: Path, root: Path):
    return signature(path) if plan.get('identity', 'gba-payload-sha256-v1') == 'gba-payload-sha256-v1' else observation(path, root)


def validate_plan(plan: dict) -> None:
    """Revalidate XML, complete ROM observations, and incoming media."""
    nas, source = Path(plan['nas_root']), Path(plan['device_root'])
    if plan['xml_digests'] != _xml_digests(plan):
        raise ValueError('Gamelist changed after planning; no import performed')
    for row in plan['matched']:
        source_root = safe_path(source, row.get('source_system_root', '.'))
        if row['source_signature'] != _rom_observation(plan, safe_path(source, row['game']), source_root) or row['target_signature'] != _rom_observation(plan, safe_path(nas, row['nas_game']), nas):
            raise ValueError('ROM changed after identity verification; no import performed')
    for row in plan['media']:
        if row['action'] == 'copy':
            path = safe_path(source, row['source'])
            if signature(path) != row['signature'] or digest(path) != row['sha256']:
                raise ValueError('Source media changed after planning; no import performed')


def apply_plan(plan: dict, original: ET.Element, staged: ET.Element, *,
               verbose: bool = False, progress=print) -> bool:
    """Revalidate observations, publish media without clobbering, then save XML."""
    validate_plan(plan)
    nas, source = Path(plan['nas_root']), Path(plan['device_root'])
    plan['published_media'] = []
    for row in plan['media']:
        destination = safe_path(nas, row['path'])
        if row['action'] == 'link-existing':
            if not valid_media(destination, row['field']):
                raise ValueError('NAS media changed before linking')
            continue
        if verbose:
            progress(f"  COPYING {row['field']}: {row['game']} -> {row['path']}", flush=True)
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
            if verbose:
                progress(f"  COPIED {row['field']}: {row['path']} (XML update pending)", flush=True)
        finally:
            Path(temporary).unlink(missing_ok=True)
    changed = write_gamelist(safe_path(nas, 'gamelist.xml'), staged, expected=original)
    if verbose:
        for row in plan['fills']:
            progress(f"  FILLED {row['field']}: {row['nas_game']}", flush=True)
        for row in plan['media']:
            progress(f"  LINKED {row['field']}: {row['nas_game']} -> {row['path']}", flush=True)
        progress(f"  GAMELIST {'updated' if changed else 'unchanged'}: {nas / 'gamelist.xml'}", flush=True)
    return changed


def run_reconciliation(config: dict, name: str, systems: list[str] | None, *, dest: str | None,
                       execute: bool = False, report: str | None = None,
                       rehash: bool = False, no_hash_cache: bool = False, verbose: bool = False) -> bool:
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
    available = selected_systems(profile, mappings)
    selected = list(dict.fromkeys(systems if systems is not None else available))
    if not selected:
        raise ValueError('No systems selected for incoming reconciliation')
    invalid = [system for system in selected if system not in available]
    if invalid:
        raise ValueError('Systems must be included and not excluded in the device profile: ' + ', '.join(invalid))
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
    print('Incoming reconciliation: ' + ('EXECUTE' if execute else 'PREVIEW'), flush=True)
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
    jobs, skipped = [], []
    with PayloadHashCache(cache_path, rehash=rehash) as payload_cache:
        for system in selected:
            nas = safe_path(root, str(mappings[system]['nas']))
            aliases = layouts[profile['target']].get(system, [])
            present = [alias for alias in aliases if safe_path(device, alias).is_dir()]
            reason = ('NAS folder unavailable' if not nas.is_dir() else
                      'no mapped device folder present' if not present else
                      'NAS gamelist.xml unavailable' if not safe_path(nas, 'gamelist.xml').is_file() else
                      'device gamelist.xml unavailable' if any(not safe_path(device, alias + '/gamelist.xml').is_file() for alias in present) else None)
            if reason:
                if systems is not None:
                    raise ValueError(f'{system}: {reason}')
                skipped.append({'system': system, 'reason': reason})
                print(f'{system}: skipped; {reason}', flush=True)
                continue
            print(f'{system}: checking local ROM identity and incoming metadata/media...', flush=True)
            item, original, staged = plan_system(
                nas, device, aliases, system=system,
                folder_based=bool(mappings[system].get('folder_based')),
                payload_cache=payload_cache, associations=associations.get(system),
                skip_fields=skip_fields.get(system), verbose=verbose)
            item.update(profile=name, status='preview')
            jobs.append((item, original, staged))
        stats = payload_cache.summary()
    print(f"Payload hashes: {stats['hits']} reused; {stats['hashed']} freshly calculated", flush=True)
    if len(jobs) == 1:
        plan = jobs[0][0]
        plan['skipped_systems'] = skipped
    else:
        totals = Counter()
        for item, _, _ in jobs:
            totals.update(item['counts'])
        plan = {'version': 1, 'mode': 'library-bootstrap-import', 'profile': name,
                'created_at': datetime.now(timezone.utc).isoformat(),
                'nas_root': str(root), 'device_root': str(device),
                'systems': [item for item, _, _ in jobs], 'skipped_systems': skipped,
                'counts': dict(totals), 'status': 'preview'}
    plan['hash_cache'] = stats
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as handle:
            json.dump(plan, handle, indent=2)

    def save_report():
        if not output:
            return
        fd, temporary = tempfile.mkstemp(prefix='.reconcile-report-', dir=output.parent)
        try:
            with os.fdopen(fd, 'w') as handle:
                json.dump(plan, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, output)
        finally:
            Path(temporary).unlink(missing_ok=True)

    try:
        if execute:
            # Validate every system before the first write; individual systems
            # are rechecked again at publication and journaled independently.
            for item, _, _ in jobs:
                validate_plan(item)
            plan['status'] = 'applying'
            save_report()
            for item, original, staged in jobs:
                print(f"{item['system']}: importing missing NAS values...", flush=True)
                item['status'] = 'applying'
                save_report()
                try:
                    item['xml_changed'] = apply_plan(item, original, staged, verbose=verbose)
                    item['status'] = 'complete'
                except Exception as exc:
                    item['status'] = 'failed'
                    item['failure'] = str(exc)
                    raise
                save_report()
            plan['status'] = 'complete'
    except Exception as exc:
        plan['status'] = 'failed'
        plan['failure'] = str(exc)
        raise
    finally:
        save_report()
        if output:
            print(f'Saved reconciliation report: {output}', flush=True)
    for item, _, _ in jobs:
        print(item['system'] + ': ' + ', '.join(f'{k}={v}' for k, v in item['counts'].items()), flush=True)
    for category, label in [('fills', 'text fields'), ('media', 'media')]:
        counts = Counter(row['field'] for item, _, _ in jobs for row in item[category])
        print(('Imported' if execute else 'Proposed') + ' ' + label + ': ' +
              (', '.join(f'{key}={value}' for key, value in sorted(counts.items())) or 'none'), flush=True)
    print('Conflicts and personal fields were preserved for review; no sync baseline or deletion decisions were created.', flush=True)
    return True
