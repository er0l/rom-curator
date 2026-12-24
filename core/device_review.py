"""Explicit GBA restore/exclusion decisions for a UUID-bound mounted card.

This is a reviewed-items receipt, not a complete bidirectional sync baseline.
No NAS removals, device overwrites, or XML replacement are performed here.
"""

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from core.device_reconcile import device_path, digest, rom_digest, signature
from core.media import path_key, read_gamelist, safe_path


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def device_identity(root: Path) -> dict:
    """Use partition UUID plus the ROM root's path within that filesystem."""
    result = subprocess.run(['findmnt', '--json', '--target', str(root), '--output', 'UUID,TARGET,FSROOT'],
                            check=True, capture_output=True, text=True)
    mounts = json.loads(result.stdout).get('filesystems', [])
    if len(mounts) != 1 or not mounts[0].get('uuid'):
        raise ValueError('A mounted filesystem UUID is required for device review')
    mount = mounts[0]
    relative = root.resolve().relative_to(Path(mount['target']).resolve())
    within_fs = (Path(mount.get('fsroot') or '/') / relative).as_posix().lstrip('/') or '.'
    return {'filesystem_uuid': mount['uuid'], 'roms_relative': within_fs}


def _snapshot(path: Path):
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Expected a regular non-symlink file: {path}')
    return [path.stat().st_dev, *signature(path)]


def _root_snapshot(path: Path) -> list[int]:
    stat = path.stat()
    return [stat.st_dev, stat.st_ino]


def _json_new(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise ValueError('Review output already exists; choose a new filename') from None
    with os.fdopen(fd, 'w') as handle:
        json.dump(value, handle, indent=2)
        handle.write('\n')


def _json_replace(path: Path, value: dict) -> None:
    fd, temp = tempfile.mkstemp(prefix='.device-state-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as handle:
            json.dump(value, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def state_path(config: dict, profile: str, identity: dict) -> Path:
    if Path(profile).name != profile or profile in ('', '.', '..'):
        raise ValueError('Profile name must be one safe path component')
    root = Path(config['paths'].get('device_state', Path(config['paths']['exports']) / '.device-state')).absolute()
    root = safe_path(Path(root.anchor), root.relative_to(root.anchor).as_posix())
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return safe_path(root, profile + '/' + key + '.json')


def load_state(config: dict, profile: str, identity: dict, nas_root: Path) -> tuple[dict, Path]:
    path = state_path(config, profile, identity)
    if path.exists():
        state = json.loads(path.read_text())
        if (state.get('version') != 1 or state.get('profile') != profile or
                state.get('identity') != identity or state.get('nas_root') != str(nas_root)):
            raise ValueError('Stored device decisions do not match this profile/card/NAS')
        if any(not isinstance(state.get(key), dict) for key in ('exclusions', 'decisions', 'restored')):
            raise ValueError('Stored device decision state is malformed')
        for relative in state['exclusions']:
            safe_path(nas_root, relative)
    else:
        state = {'version': 1, 'profile': profile, 'identity': identity, 'nas_root': str(nas_root),
                 'exclusions': {}, 'decisions': {}, 'restored': {},
                 'baseline_scope': 'reviewed items only; not a full sync baseline'}
    return state, path


def context(config: dict, profile: str, dest: str | None) -> dict:
    from core.workflows import configured, definitions
    from core.profiles import load_profiles, selected_systems, validate_profile
    config = configured(config)
    mappings, layouts = definitions(config)
    profiles = load_profiles(config['paths']['profiles'])
    if profile not in profiles:
        raise ValueError('Unknown device profile')
    data = profiles[profile]
    issues = [x.message for x in validate_profile(data, mappings, layouts) if x.level == 'error']
    if issues or 'gba' not in selected_systems(data, mappings):
        raise ValueError('; '.join(issues) or 'GBA must be included in the profile')
    value = dest or (data.get('rsync') or {}).get('dest')
    if not value or ':' in value:
        raise ValueError('Device review requires a local mounted ROM root via --dest')
    device = Path(value).expanduser().absolute()
    nas_root = Path(config['paths']['roms']).absolute()
    for path in (device, nas_root):
        safe_path(Path(path.anchor), path.relative_to(path.anchor).as_posix())
        if not path.is_dir():
            raise ValueError(f'ROM root unavailable: {path}')
    if device.is_relative_to(nas_root) or nas_root.is_relative_to(device):
        raise ValueError('Device and NAS roots must be separate')
    aliases = [safe_path(device, a) for a in layouts[data['target']].get('gba', []) if safe_path(device, a).is_dir()]
    if len(aliases) != 1:
        raise ValueError('Exactly one existing GBA device folder is required')
    nas = safe_path(nas_root, str(mappings['gba']['nas']))
    card = aliases[0]
    if not safe_path(nas, 'gamelist.xml').is_file() or not safe_path(card, 'gamelist.xml').is_file():
        raise ValueError('Both GBA gamelists must exist')
    identity = device_identity(device)
    state, path = load_state(config, profile, identity, nas_root)
    if path.resolve().is_relative_to(device.resolve()):
        raise ValueError('Device decision state must be outside the card ROM root')
    return {'config': config, 'profile': profile, 'profile_data': data, 'nas_root': nas_root,
            'nas': nas, 'device': device, 'card': card, 'identity': identity,
            'state': state, 'state_path': path}


def _entries(path: Path, *, card=False) -> dict:
    result = {}
    for game in read_gamelist(path).findall('game'):
        value = (game.findtext('path') or '').strip()
        if not value:
            continue
        key = (device_path(path.parent, value, path.parent.name).relative_to(path.parent).as_posix()
               if card else path_key(value, path.parent))
        safe_path(path.parent, key)
        if key in result:
            raise ValueError(f'Duplicate game path in {path}: {key}')
        result[key] = game
    return result


def make_review(ctx: dict, source_report: Path, *, snapshot: dict | None = None,
                source_sha256: str | None = None) -> dict:
    report = snapshot if snapshot is not None else json.loads(source_report.read_text())
    if (report.get('mode') != 'gba-bootstrap-import' or report.get('profile') != ctx['profile'] or
            report.get('nas_root') != str(ctx['nas']) or report.get('device_root') != str(ctx['card'])):
        raise ValueError('Reconciliation report is for a different profile or ROM root')
    snapshot = {k: report[k] for k in ('mode', 'profile', 'nas_root', 'device_root')}
    snapshot['conflicts'] = [{'game': row['game'], 'field': 'ROM'} for row in report['conflicts'] if row['field'] == 'ROM']
    snapshot['unmatched'] = [{'game': row['game'], 'reason': row['reason']} for row in report['unmatched']]
    nas, card = ctx['nas'], ctx['card']
    ng, cg = _entries(nas / 'gamelist.xml'), _entries(card / 'gamelist.xml', card=True)
    associations = ((ctx['profile_data'].get('reconciliation') or {}).get('associations') or {}).get('gba') or {}
    live = {k for k in ng if safe_path(nas, k).is_file() and Path(k).suffix.lower() in ('.zip', '.gba')}
    def candidates(key):
        if key in associations:
            target = path_key(associations[key]); safe_path(nas, target)
            return [target] if target in ng else []
        if key in ng:
            return [key]
        return [k for k in live if Path(k).parent == Path(key).parent and Path(k).stem == Path(key).stem]
    claims = Counter(v[0] for key in cg if len(v := candidates(key)) == 1)
    missing = {key for key in cg if _snapshot(safe_path(card, key)) is None}
    differing = {x['game'] for x in report['conflicts'] if x['field'] == 'ROM'}
    unmatched = {x['game'] for x in report['unmatched'] if 'device ROM missing' not in x['reason']}
    items = []
    for key in sorted(missing | differing | unmatched):
        if key not in cg:
            continue
        source = safe_path(card, key)
        choices = candidates(key)
        target = choices[0] if len(choices) == 1 and claims[choices[0]] == 1 else None
        destination = safe_path(nas, target) if target else None
        if key in missing:
            kind = 'missing-device'
            allowed = ['undecided', 'keep-off', 'include']
            if target in live and destination.suffix.lower() == source.suffix.lower():
                allowed.insert(1, 'restore')
        else:
            kind = 'rom-difference' if key in differing else 'unmatched-variant'
            allowed = ['undecided', 'keep-both' if kind == 'rom-difference' and target in live else 'keep-device']
        row = {'kind': kind, 'device_path': key, 'nas_path': target,
               'title': cg[key].findtext('name') or Path(key).stem,
               'device_observed': _snapshot(source),
               'nas_observed': _snapshot(destination) if destination else None,
               'allowed': allowed, 'decision': 'undecided',
               'basis': 'current missing-file check' if key in missing else 'earlier reconciliation; no replacement implied'}
        row['id'] = hashlib.sha256(json.dumps([kind, key, target]).encode()).hexdigest()
        if target:
            relative = destination.relative_to(ctx['nas_root']).as_posix()
            row['currently_excluded'] = relative in ctx['state']['exclusions']
        else:
            row['currently_excluded'] = False
        previous = ctx['state']['decisions'].get(row['id'], {})
        same_files = all(previous.get('item', {}).get(k) == row[k] for k in ('device_observed', 'nas_observed'))
        row['current_resolution'] = ('keep-off' if row['currently_excluded'] else
                                     previous['decision'] if same_files and previous.get('decision') in ('keep-both', 'keep-device', 'include')
                                     else 'undecided')
        items.append(row)
    priority = {'missing-device': 0, 'unmatched-variant': 1, 'rom-difference': 2}
    items.sort(key=lambda row: (priority[row['kind']], row['device_path']))
    return {'version': 1, 'mode': 'gba-device-review', 'created_at': _stamp(),
            'profile': ctx['profile'], 'identity': ctx['identity'],
            'nas_root': str(ctx['nas_root']), 'device_root': str(ctx['device']),
            'source_report': str(source_report.absolute()),
            'source_report_sha256': source_sha256 or digest(source_report),
            'source_snapshot': snapshot,
            'source_snapshot_sha256': hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest(),
            'xml_digests': [digest(nas / 'gamelist.xml'), digest(card / 'gamelist.xml')],
            'root_observations': [_root_snapshot(ctx['nas_root']), _root_snapshot(ctx['device'])],
            'state_digest': digest(ctx['state_path']) if ctx['state_path'].exists() else None,
            'status': 'preview', 'items': items, 'applied': []}


def _evidence(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != 'decision'}


def reviewed_choices(saved: dict, fresh: dict) -> dict:
    for key in ('version', 'mode', 'profile', 'identity', 'nas_root', 'device_root', 'source_report',
                'source_report_sha256', 'source_snapshot', 'source_snapshot_sha256',
                'xml_digests', 'root_observations', 'state_digest'):
        if saved.get(key) != fresh[key]:
            raise ValueError(f'Review is stale or changed ({key}); create a fresh review')
    rows = {row['id']: row for row in fresh['items']}
    if len(saved.get('items', [])) != len(rows):
        raise ValueError('Review items changed; create a fresh review')
    seen = set()
    for row in saved['items']:
        ident = row.get('id')
        if ident in seen or ident not in rows or _evidence(row) != _evidence(rows[ident]):
            raise ValueError('Review evidence changed; only edit decision values')
        seen.add(ident)
        if row.get('decision') not in rows[ident]['allowed']:
            raise ValueError(f'Invalid decision for {row.get("device_path")}')
        rows[ident]['decision'] = row['decision']
    return fresh


def choose_interactively(review: dict) -> None:
    print('Choices are saved to the review. Applying them requires --execute.')
    shortcuts = {'u': 'undecided', 'r': 'restore', 'k': 'keep-off', 'i': 'include', 'b': 'keep-both', 'd': 'keep-device'}
    for index, row in enumerate(review['items'], 1):
        print(f"\n[{index}/{len(review['items'])}] {row['kind']}: {row['device_path']}")
        nas_label = row['nas_path'] or 'no unique associated entry'
        if row['nas_path'] and row['nas_observed'] is None:
            nas_label += ' (file missing)'
        print('NAS: ' + nas_label)
        print('Saved resolution: ' + row['current_resolution'])
        for key, value in shortcuts.items():
            if value in row['allowed']:
                print(f'  {key} {value}')
        value = input(f"Choose [keep {row['decision']}], or q to stop reviewing: ").strip()
        if value.lower() == 'q':
            break
        if value:
            if shortcuts.get(value.lower()) not in row['allowed']:
                raise ValueError('Choose a displayed letter')
            row['decision'] = shortcuts[value.lower()]


@contextmanager
def _state_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = path.with_suffix('.lock')
    safe_path(path.parent, lock.name)
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another review is applying decisions for this card; retry after it finishes') from None
        yield
    finally:
        os.close(fd)


def apply_review(ctx: dict, review: dict, output: Path) -> None:
    selected = [row for row in review['items'] if row['decision'] != 'undecided']
    if not selected and not ctx['state_path'].exists():
        review['status'] = 'complete'; _json_replace(output, review)
        return
    with _state_lock(ctx['state_path']):
        fresh = make_review(ctx, Path(review['source_report']), snapshot=review['source_snapshot'],
                            source_sha256=review['source_report_sha256'])
        reviewed_choices(review, fresh)
        state, _ = load_state(ctx['config'], ctx['profile'], ctx['identity'], ctx['nas_root'])
        required = sum(row['nas_observed'][1] for row in selected if row['decision'] == 'restore')
        if required > shutil.disk_usage(ctx['card']).free:
            raise ValueError('Not enough card space for selected restores')
        review['status'] = 'applying'; _json_replace(output, review)
        for index, row in enumerate(selected, 1):
            print(f"Applying {index}/{len(selected)}: {row['decision']} — {row['device_path']}", flush=True)
            # Revalidate roots, XML and this item's observations before each action.
            if (device_identity(ctx['device']) != review['identity'] or
                    [_root_snapshot(ctx['nas_root']), _root_snapshot(ctx['device'])] != review['root_observations'] or
                    [digest(ctx['nas'] / 'gamelist.xml'), digest(ctx['card'] / 'gamelist.xml')] != review['xml_digests']):
                raise ValueError('Card, NAS or XML changed during review application')
            source = safe_path(ctx['nas'], row['nas_path']) if row['nas_path'] else None
            target = safe_path(ctx['card'], row['device_path'])
            if (_snapshot(target) != row['device_observed'] or
                    (_snapshot(source) if source else None) != row['nas_observed']):
                raise ValueError(f'ROM changed since review: {row["device_path"]}')
            action = row['decision']
            relative = (source.relative_to(ctx['nas_root']).as_posix() if source else
                        (ctx['nas'].relative_to(ctx['nas_root']) / row['device_path']).as_posix())
            if action == 'restore':
                payload = rom_digest(source)
                target.parent.mkdir(parents=True, exist_ok=True)
                safe_path(ctx['card'], row['device_path'])
                fd, temp = tempfile.mkstemp(prefix='.restore-', suffix=source.suffix, dir=target.parent)
                try:
                    with os.fdopen(fd, 'wb') as out, source.open('rb') as handle:
                        copied = 0
                        while chunk := handle.read(1024 * 1024):
                            copied += len(chunk)
                            if copied > row['nas_observed'][1]:
                                raise ValueError('NAS ROM grew while copying')
                            out.write(chunk)
                        out.flush(); os.fsync(out.fileno())
                    if rom_digest(Path(temp)) != payload or _snapshot(source) != row['nas_observed']:
                        raise ValueError('NAS ROM changed or restore copy failed verification')
                    if (device_identity(ctx['device']) != review['identity'] or
                            _root_snapshot(ctx['device']) != review['root_observations'][1]):
                        raise ValueError('Mounted card changed while staging the restore')
                    os.chmod(temp, 0o644)
                    safe_path(ctx['card'], row['device_path'])
                    os.link(temp, target)  # Atomic publication; never overwrite a card file.
                finally:
                    Path(temp).unlink(missing_ok=True)
                state['exclusions'].pop(relative, None)
                state['restored'][relative] = {'device_path': row['device_path'], 'payload_sha256': payload,
                                                'completed_at': _stamp(), 'device_observed': _snapshot(target)}
            elif action == 'keep-off':
                state['exclusions'][relative] = {'device_path': row['device_path'], 'recorded_at': _stamp()}
            elif action == 'include':
                state['exclusions'].pop(relative, None)
            state['decisions'][row['id']] = {'decision': action, 'item': _evidence(row), 'recorded_at': _stamp()}
            review['applied'].append({'id': row['id'], 'decision': action, 'device_path': row['device_path']})
            _json_replace(output, review)
            _record_pending(state, review)
            _json_replace(ctx['state_path'], state)
        _record_pending(state, review)
        _json_replace(ctx['state_path'], state)
        review['status'] = 'complete'; _json_replace(output, review)


def _record_pending(state: dict, review: dict) -> None:
    completed = {row['id'] for row in review['applied']}
    state['pending_review'] = [dict(kind=row['kind'], device_path=row['device_path'])
                               for row in review['items']
                               if row['id'] not in completed and row['current_resolution'] == 'undecided']
    state['preserved_variants'] = [row['device_path'] for row in review['items']
                                   if row['kind'] != 'missing-device' and
                                   (row['current_resolution'] in ('keep-both', 'keep-device') or
                                    (row['id'] in completed and row['decision'] in ('keep-both', 'keep-device')))]


def run_review(config: dict, profile: str, *, dest: str | None, from_report: str | None = None,
               review_path: str | None = None, output: str | None = None,
               interactive: bool = False, execute: bool = False) -> dict:
    print('Device review: ' + ('EXECUTE' if execute else 'PREVIEW'), flush=True)
    ctx = context(config, profile, dest)
    if bool(from_report) == bool(review_path):
        raise ValueError('Choose either --from-report or --review')
    saved = json.loads(Path(review_path).read_text()) if review_path else None
    if saved is not None and saved.get('identity') != ctx['identity']:
        raise ValueError('This review belongs to a different card UUID or ROM directory')
    source = Path(saved['source_report'] if saved else from_report).expanduser().absolute()
    print('Inspecting current GBA ROM paths and saved decisions...', flush=True)
    snapshot = saved.get('source_snapshot') if saved else None
    if snapshot and snapshot['device_root'] != str(ctx['card']):
        # Existing reviews carry a UUID binding, unlike an initial import report.
        # Freshen the mountpoint while retaining only the earlier triage facts.
        snapshot = dict(snapshot, device_root=str(ctx['card']))
    result = make_review(ctx, source, snapshot=snapshot,
                         source_sha256=saved.get('source_report_sha256') if saved else None)
    if saved is not None:
        if saved.get('status') in ('complete', 'failed', 'applying'):
            if execute and not interactive:
                raise ValueError('Do not replay an executed review; open it without --execute to start a fresh review')
            print('Starting a fresh review from the earlier outcome; previous actions are not replayed.', flush=True)
        else:
            try:
                result = reviewed_choices(saved, result)
            except ValueError as exc:
                if execute or str(exc).startswith('Invalid decision'):
                    raise
                print('Review observations changed; starting fresh with new decisions undecided.', flush=True)
    restorable = sum('restore' in row['allowed'] for row in result['items'])
    print(f"Review: {len(result['items'])} items; {restorable} missing games have restorable NAS copies", flush=True)
    if interactive:
        if execute:
            print('Execution requested: selected actions apply after you finish choosing.', flush=True)
        choose_interactively(result)
    target = (Path(output).expanduser().absolute() if output else
              Path(ctx['config']['paths']['reports']) / ('device-review-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json'))
    if target.resolve().is_relative_to(ctx['device'].resolve()):
        raise ValueError('Review output must be outside the card ROM root')
    if output and target.resolve().is_relative_to(ctx['nas_root'].resolve()):
        raise ValueError('Explicit review output must be outside the NAS ROM root')
    safe_path(Path(target.anchor), target.relative_to(target.anchor).as_posix())
    if target == ctx['state_path'] or target == source or (review_path and target == Path(review_path).absolute()):
        raise ValueError('Review output must be separate from inputs and decision state')
    result['output_path'] = str(target)
    _json_new(target, result)
    try:
        if execute:
            apply_review(ctx, result, target)
    except BaseException as exc:
        result['status'] = 'failed'; result['failure'] = str(exc); _json_replace(target, result)
        raise
    print('Items: ' + ', '.join(f'{k}={v}' for k, v in Counter(r['kind'] for r in result['items']).items()))
    print('Decisions: ' + ', '.join(f'{k}={v}' for k, v in Counter(r['decision'] for r in result['items']).items()))
    pending = sum(r['decision'] == 'undecided' and r['current_resolution'] == 'undecided' for r in result['items'])
    print(f'Items still needing a decision: {pending}')
    print(f'Saved review: {target}')
    print('NAS removals and XML replacement are disabled. Receipts cover reviewed items only.')
    return result


def sync_exclusions(config: dict, profile: str, destination: str, nas_root: Path, *,
                    enforce_review: bool = True, systems: list[str] | None = None) -> set[str]:
    """Only ordinary local device sync consumes this card's persisted keep-off list."""
    if systems is not None and 'gba' not in systems:
        return set()
    root = state_path(config, profile, {'probe': True}).parent
    if not root.exists() or not list(root.glob('*.json')):
        return set()
    if ':' in destination or not Path(destination).is_dir():
        raise ValueError('Local mounted card is required to honor saved per-card decisions')
    device = Path(destination).absolute()
    identity = device_identity(device)
    state, _ = load_state(config, profile, identity, nas_root)
    if enforce_review and (state.get('pending_review') or state.get('preserved_variants')):
        raise ValueError('Saved card review has unresolved games or preserved variants. '
                         'Use device review for targeted restores; ordinary sync would replace '
                         'the card gamelist. Full variant-preserving outbound sync is not implemented yet.')
    return set(state['exclusions'])
