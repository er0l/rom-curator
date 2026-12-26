"""Detect ScummVM games and apply reviewed launcher-only consolidation plans."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from configparser import ConfigParser
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from core.gamelist import game_entries, merge_game, write_gamelist
from core.media import MEDIA_FOLDERS, path_key, read_gamelist, safe_path
from core.metadata_compare import _destination, _root, _signature


SCHEMA = 'scummvm-consolidation-v1'
MANIFEST = '.curator-scummvm.json'
EXTENSIONS = {'.svm', '.scummvm'}
IDENTIFIER = re.compile(r'^[a-zA-Z0-9_-]+$')


def _read(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError(f'Not a regular file: {path}')
        data = handle.read()
        if _signature(before) != _signature(os.fstat(handle.fileno())):
            raise ValueError(f'File changed while reading: {path}')
    return data


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest(path: Path, signature: list[int]) -> str:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as handle:
        if list(_signature(os.fstat(handle.fileno()))) != signature:
            raise ValueError(f'Game data changed before hashing: {path}')
        digest = hashlib.file_digest(handle, 'sha256').hexdigest()
        if list(_signature(os.fstat(handle.fileno()))) != signature:
            raise ValueError(f'Game data changed while hashing: {path}')
    if list(_signature(path.lstat())) != signature:
        raise ValueError(f'Game data changed after hashing: {path}')
    return digest


def _detector(binary: str, folder: Path) -> dict:
    """Use detection first; --add writes structured results only in a temp config."""
    with tempfile.TemporaryDirectory(prefix='curator-scummvm-detect-') as temporary:
        tmp = Path(temporary)
        args = [binary, f'--config={tmp / "scummvm.ini"}', f'--logfile={tmp / "scummvm.log"}']
        env = {**os.environ, 'SDL_VIDEODRIVER': 'dummy', 'SDL_AUDIODRIVER': 'dummy',
               'XDG_CONFIG_HOME': temporary, 'XDG_CACHE_HOME': temporary, 'LC_ALL': 'C'}

        def run(options):
            try:
                result = subprocess.run([*args, *options], cwd=temporary, env=env,
                                        capture_output=True, text=True, errors='replace', timeout=120)
            except subprocess.TimeoutExpired:
                raise ValueError('ScummVM detector timed out after 120 seconds') from None
            if result.returncode:
                raise ValueError(f'ScummVM exited {result.returncode}: {result.stderr[-500:]}'.replace(temporary, '<detector-temp>'))
            return (result.stdout + result.stderr).replace(temporary, '<detector-temp>')

        output = run([f'--path={folder}', '--detect'])
        candidates = [line.split()[0] for line in output.splitlines()
                      if re.match(r'^[a-zA-Z0-9_-]+:[a-zA-Z0-9_-]+\s', line)]
        if len(candidates) != 1 or any(text in output.lower() for text in
                                     ('unknown game variant', 'unknown variant', 'not yet supported')):
            return {'status': 'review', 'reason': 'No unique recognized variant',
                    'candidates': candidates, 'diagnostic': output[-4000:]}
        output = run([f'--path={folder}', '--add'])
        config = ConfigParser(interpolation=None, strict=True)
        config.read(tmp / 'scummvm.ini', encoding='utf-8')
        games = [dict(config[section], target=section) for section in config.sections()
                 if config.has_option(section, 'gameid') and config.has_option(section, 'path')]
        if len(games) != 1:
            return {'status': 'review', 'reason': 'Detector configuration is ambiguous', 'candidates': candidates}
        game = games[0]
        if any(not IDENTIFIER.fullmatch(game.get(field, '')) for field in ('engineid', 'gameid', 'target')):
            raise ValueError('Detector returned unsafe or missing game identifiers')
        if Path(game['path']) != folder or f"{game['engineid']}:{game['gameid']}" != candidates[0]:
            raise ValueError('Detection/configuration disagreement')
        return {'status': 'detected', **{key: game.get(key, '') for key in
                ('engineid', 'gameid', 'target', 'description', 'language', 'platform', 'extra')}}


def _inventory(root: Path):
    files, launchers, folders, errors = {}, {}, {}, []
    excluded = set(MEDIA_FOLDERS) | {'launchers', 'saves', 'save', 'states'}
    for entry in sorted(root.iterdir()):
        if entry.name.startswith('.') or entry.name.startswith('_') or entry.name in excluded:
            continue
        if entry.is_symlink():
            raise ValueError(f'Symlink paths are not managed: {entry}')
        if entry.is_dir():
            folders[entry.name] = {'folder': entry.name, 'files': {}}
    for directory, dirs, names in os.walk(root, followlinks=False):
        relative_dir = Path(directory).relative_to(root)
        dirs[:] = sorted(n for n in dirs if relative_dir.parts or
                         (not n.startswith('.') and (n in folders or n == 'launchers')))
        for name in dirs:
            if (Path(directory) / name).is_symlink():
                raise ValueError(f'Symlink game directories are not managed: {Path(directory) / name}')
        for name in sorted(names):
            if name.startswith('.') and not relative_dir.parts:
                continue
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            # Parent directories were checked once above. Avoid repeating all
            # ancestor lstat calls for every file on a large NAS tree.
            observed = path.lstat()
            if not stat.S_ISREG(observed.st_mode):
                raise ValueError(f'Non-regular game file: {path}')
            signature = list(_signature(observed))
            files[relative] = signature
            if path.suffix.casefold() in EXTENSIONS:
                if observed.st_size > 4096:
                    errors.append({'launcher': relative, 'reason': 'Oversized launcher'})
                    continue
                launchers[relative] = {'text': _read(path).decode('utf-8-sig', errors='replace').strip(),
                                       'sha256': _sha(_read(path))}
            elif relative_dir.parts and relative_dir.parts[0] in folders:
                folders[relative_dir.parts[0]]['files'][path.relative_to(root / relative_dir.parts[0]).as_posix()] = signature
    for special in ('gamelist.xml', MANIFEST):
        path = safe_path(root, special)
        if path.exists():
            files[special] = list(_signature(path.lstat()))
    return files, launchers, folders, errors


def _xml_changes(root: Path, mapping: dict[str, str], titles: dict[str, str], conflicts: str):
    original = read_gamelist(root / 'gamelist.xml')
    game_entries(original, path_root=root)
    xml = deepcopy(original)
    groups = defaultdict(list)
    for game in xml.findall('game'):
        key = path_key(game.findtext('path') or '', root)
        if key in mapping:
            groups[mapping[key]].append(game)
    blocked = []
    for target, games in groups.items():
        # Compare full elements/attributes, including personal/custom fields.
        values = defaultdict(set)
        attributes = defaultdict(set)
        for game in games:
            for key, value in game.attrib.items():
                attributes[key].add(value)
            for child in game:
                if child.tag != 'path' and (child.attrib or len(child) or (child.text or '').strip()):
                    copy = deepcopy(child)
                    copy.tail = None
                    values[child.tag].add(ET.tostring(copy, encoding='unicode'))
        if conflicts == 'review' and any(len(v) > 1 for v in [*values.values(), *attributes.values()]):
            blocked.append(target)
            continue
        merged = deepcopy(games[0])
        merged.find('path').text = './' + target
        for game in games[1:]:
            for key, value in game.attrib.items():
                merged.attrib.setdefault(key, value)
            for child in game:
                if child.tag == 'path':
                    continue
                existing = merged.find(child.tag) if isinstance(child.tag, str) else None
                if existing is None:
                    merged.append(deepcopy(child))
                elif not existing.attrib and not len(existing) and not (existing.text or '').strip():
                    merged.remove(existing)
                    merged.append(deepcopy(child))
        position = list(xml).index(games[0])
        for game in games:
            xml.remove(game)
        xml.insert(position, merged)
    for target, title in titles.items():
        if target not in blocked:
            merge_game(xml, './' + target, {'name': title})
    return original, xml, blocked


def build_plan(target: Path, *, binary: str = 'scummvm', format: str = 'libretro',
               device_root: str | None = None, conflicts: str = 'review', progress=print) -> dict:
    root = _root(target)
    if format not in {'libretro', 'unofficialos'} or conflicts not in {'review', 'first'}:
        raise ValueError('Invalid launcher format or conflict policy')
    if format == 'unofficialos' and (not device_root or not PurePosixPath(device_root).is_absolute()
                                    or '..' in PurePosixPath(device_root).parts or any(c in device_root for c in '\n\r\0')):
        raise ValueError('UnofficialOS requires --device-root with the device ScummVM directory')
    executable = shutil.which(binary)
    if executable is None:
        raise ValueError('ScummVM is required for detection. Install it or pass --scummvm /path/to/scummvm')
    executable = str(Path(executable).absolute())
    with tempfile.TemporaryDirectory(prefix='curator-scummvm-version-') as tmp:
        result = subprocess.run([executable, f'--config={tmp}/config.ini', f'--logfile={tmp}/log', '--version'],
                                cwd=tmp, capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise ValueError('ScummVM could not start: ' + result.stderr[-500:])
        version = next((line for line in result.stdout.splitlines() if line.startswith('ScummVM ')), None)
        if version is None:
            raise ValueError('Cannot identify ScummVM detector version')
    progress('ScummVM consolidation: PREVIEW — game data and launchers are unchanged')
    progress('Indexing game data and launchers...')
    files, launchers, folders, errors = _inventory(root)
    case_names = Counter(name.casefold() for name in folders)
    def detect(name):
        try:
            return _detector(executable, root / name)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            return {'status': 'review', 'reason': str(error)}

    progress(f'Detecting {len(folders)} folders with two isolated detector processes...')
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = {}
        for name, folder in folders.items():
            if case_names[name.casefold()] > 1:
                folder.update(status='review', reason='Case-colliding game directories')
            else:
                pending[pool.submit(detect, name)] = name
        for number, future in enumerate(as_completed(pending), 1):
            name = pending[future]
            folders[name].update(future.result())
            progress(f'Detected {number}/{len(pending)}: {name} — {folders[name]["status"]}')
    # A matching detector ID alone never proves duplicate versions/copies.
    shapes = defaultdict(list)
    for name, row in folders.items():
        if row['status'] == 'detected':
            identity = tuple(row.get(k) for k in ('engineid', 'gameid', 'language', 'platform', 'extra', 'description'))
            shape = tuple((path, signature[2]) for path, signature in sorted(row['files'].items()))
            shapes[(identity, shape)].append(name)
    duplicate_groups = []
    canonical = {name: name for name in folders}
    for peers in shapes.values():
        if len(peers) < 2:
            continue
        by_digest = defaultdict(list)
        for name in peers:
            progress(f'Verifying full game-data hashes: {name}')
            row = folders[name]
            hashes = [(path, _digest(root / name / path, signature)) for path, signature in sorted(row['files'].items())]
            row['data_sha256'] = _sha(json.dumps(hashes).encode())
            by_digest[row['data_sha256']].append(name)
        for same in by_digest.values():
            if len(same) > 1:
                # Prefer an existing nested hook, then stable lexical ordering.
                chosen = min(same, key=lambda n: (not any(p.startswith(n + '/') for p in launchers), n))
                duplicate_groups.append({'canonical': chosen, 'copies': sorted(same), 'sha256': folders[chosen]['data_sha256']})
                canonical.update({name: chosen for name in same})
    owners = {}
    manifest_path = safe_path(root, MANIFEST)
    prior_owners = {}
    if manifest_path.exists():
        manifest = json.loads(_read(manifest_path))
        if manifest.get('schema') != SCHEMA:
            raise ValueError('Unsupported existing ScummVM manifest')
        prior_owners = {row['launcher']: row.get('folder') for row in manifest['games']}
    for path, row in launchers.items():
        if prior_owners.get(path) in folders:
            owners[path] = prior_owners[path]
            continue
        parts = Path(path).parts
        if len(parts) > 1:
            owners[path] = parts[0]
            continue
        text = row['text']
        candidates = [text, Path(path).stem]
        try:
            words = shlex.split(text)
            if '-p' in words:
                value = words[words.index('-p') + 1]
                prefix = (device_root or '/storage/roms/scummvm').rstrip('/') + '/'
                if value.startswith(prefix):
                    candidates.insert(0, value[len(prefix):])
        except (ValueError, IndexError):
            pass
        matching = {n for n in candidates if n in folders}
        if len(matching) == 1:
            owners[path] = matching.pop()
        elif len(matching) > 1:
            errors.append({'launcher': path, 'reason': 'Conflicting exact folder references; launcher retained'})
    actions, mapping = [], {}
    for name, row in folders.items():
        if row['status'] != 'detected' or canonical[name] != name:
            continue
        members = [n for n in folders if canonical[n] == name]
        old = sorted(p for p, owner in owners.items() if owner in members)
        own_roots = [Path(p).stem for p in old if len(Path(p).parts) == 1 and owners[p] == name]
        stem = own_roots[0] if len(own_roots) == 1 else row['target']
        if not IDENTIFIER.fullmatch(stem):
            stem = row['target']
        qualified = f"{row['engineid']}:{row['gameid']}"
        qualified_hooks = [p for p in old if Path(p).parent == Path(name)
                           and Path(p).suffix == '.scummvm' and launchers[p]['text'] == qualified]
        if format == 'libretro' and len(qualified_hooks) == 1:
            destination = qualified_hooks[0]
        else:
            destination = f'{name}/{stem}.scummvm' if format == 'libretro' else f'launchers/{name}.scummvm'
        content = qualified + '\n' if format == 'libretro' else shlex.join(['-p', str(PurePosixPath(device_root) / name), qualified]) + '\n'
        if destination in files and destination not in old:
            row.update(status='review', reason='Canonical launcher path already occupied')
            continue
        if destination not in files:
            try:
                _destination(root, destination)
            except (ValueError, FileExistsError) as error:
                row.update(status='review', reason=str(error))
                continue
        action = {'folder': name, 'copies': members, 'launcher': destination, 'contents': content,
                  'title': name, 'retire': [p for p in old if p != destination],
                  'engineid': row['engineid'], 'gameid': row['gameid']}
        actions.append(action)
        mapping.update({p: destination for p in [*old, destination]})
    progress('Checking existing XML associations and conflicting fields...')
    original, xml, blocked = _xml_changes(root, mapping, {a['launcher']: a['title'] for a in actions}, conflicts)
    if blocked:
        for action in actions:
            if action['launcher'] in blocked:
                folders[action['folder']].update(status='review', reason='Conflicting XML fields; review or --conflicts first required')
        actions = [a for a in actions if a['launcher'] not in blocked]
        mapping = {p: dest for p, dest in mapping.items() if dest not in blocked}
        original, xml, _ = _xml_changes(root, mapping, {a['launcher']: a['title'] for a in actions}, conflicts)
    manifest_games = [{'launcher': a['launcher'], 'folder': a['folder'], 'title': a['title'],
                       'engineid': a['engineid'], 'gameid': a['gameid'], 'sha256': _sha(a['contents'].encode())} for a in actions]
    retired = {p for a in actions for p in a['retire']}
    # Review-only launchers stay visible; no guessed identities or silent loss.
    for path, row in launchers.items():
        if path not in retired and path not in {a['launcher'] for a in actions}:
            manifest_games.append({'launcher': path, 'folder': owners.get(path), 'title': row['text'] or Path(path).stem,
                                   'sha256': row['sha256'], 'unverified': True})
    plan = {'schema': SCHEMA, 'root': str(root), 'detector': version, 'format': format,
            'device_root': device_root, 'conflicts': conflicts, 'files': files, 'launchers': launchers,
            'folders': list(folders.values()), 'duplicate_groups': duplicate_groups, 'actions': actions,
            'xml_mapping': mapping, 'xml_sha256': _sha(_read(root / 'gamelist.xml')) if (root / 'gamelist.xml').exists() else None,
            'manifest': {'schema': SCHEMA, 'games': manifest_games}, 'errors': errors}
    progress('Rechecking file snapshots before saving the plan...')
    current_files, current_launchers, current_folders, _ = _inventory(root)
    if current_files != files or current_launchers != launchers or current_folders.keys() != folders.keys():
        raise ValueError('ScummVM files changed during detection; regenerate the plan')
    progress(f"Plan: {len(actions)} canonical games; {len(duplicate_groups)} verified duplicate groups; "
             f"{sum(r['status'] == 'review' for r in folders.values())} folders need review; "
             f"{len(retired)} launchers to retire; game data is never removed")
    return plan


def save_plan(path: Path, plan: dict):
    path = path.expanduser().absolute()
    safe_path(Path(path.anchor), path.relative_to(path.anchor).as_posix())
    if path.is_relative_to(Path(plan['root'])):
        raise ValueError('Plan must be outside the ScummVM directory')
    with open(path, 'x', opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
        json.dump(plan, handle, indent=2)
        handle.write('\n')


def _plan_state(plan: dict) -> dict:
    """Diagnostics can vary between runs; all executable plan fields must agree."""
    result = deepcopy(plan)
    for folder in result['folders']:
        folder.pop('diagnostic', None)
        if folder.get('status') == 'review':
            folder.pop('reason', None)
    return result


def recycle_retired(plan: dict, backup: Path, recycle: Path) -> dict[str, str]:
    """Retain verified retired originals in the configured recycle bin."""
    root = _root(Path(plan['root']))
    recycle = _root(recycle)
    if recycle.is_relative_to(root) or root.is_relative_to(recycle):
        raise ValueError('Recycle bin must be separate from the ScummVM directory')
    archive = safe_path(recycle, backup.name.replace('scummvm-', 'scummvm-launchers-', 1))
    archive.mkdir(mode=0o700, exist_ok=True)
    recycled = {}
    for relative in sorted({p for action in plan['actions'] for p in action['retire']}):
        data = _read(safe_path(backup, relative))
        checksum = plan['launchers'][relative]['sha256']
        if _sha(data) != checksum:
            raise ValueError(f'Retired launcher backup changed: {relative}')
        destination = safe_path(archive, relative)
        destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not destination.exists():
            with open(destination, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        if _sha(_read(destination)) != checksum:
            raise ValueError(f'Recycle copy verification failed: {destination}')
        recycled[relative] = str(destination)
    return recycled


def apply_plan(plan: dict, *, binary='scummvm', recycle: Path | None = None, progress=print):
    if plan.get('schema') != SCHEMA:
        raise ValueError('Unsupported ScummVM plan')
    root = _root(Path(plan['root']))
    if any(action['retire'] for action in plan['actions']):
        if recycle is None:
            raise ValueError('A configured recycle bin is required before retiring launchers')
        recycle = _root(recycle)
        if recycle.is_relative_to(root) or root.is_relative_to(recycle):
            raise ValueError('Recycle bin must be separate from the ScummVM directory')
    fresh = build_plan(root, binary=binary, format=plan['format'], device_root=plan['device_root'],
                       conflicts=plan['conflicts'], progress=progress)
    if _plan_state(fresh) != _plan_state(plan):
        raise ValueError('ScummVM plan is stale or edited; regenerate it before execution')
    if not plan['actions']:
        progress('No verified launcher changes to apply')
        return
    original, xml, blocked = _xml_changes(root, plan['xml_mapping'], {a['launcher']: a['title'] for a in plan['actions']}, plan['conflicts'])
    if blocked:
        raise ValueError('XML conflicts changed; regenerate the plan')
    if (all(not action['retire'] and action['launcher'] in plan['launchers']
            and plan['launchers'][action['launcher']]['sha256'] == _sha(action['contents'].encode())
            for action in plan['actions'])
            and (root / MANIFEST).exists()
            and json.loads(_read(root / MANIFEST)) == plan['manifest']
            and ET.tostring(original) == ET.tostring(xml)):
        progress('Canonical launchers, manifest and XML are already up to date')
        return
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup = safe_path(root, '.curator-backups') / ('scummvm-' + stamp)
    backup.mkdir(parents=True, mode=0o700)
    touched = {'gamelist.xml', MANIFEST} | {a['launcher'] for a in plan['actions']} | {p for a in plan['actions'] for p in a['retire']}
    journal = {'status': 'backing_up', 'completed': [], 'originals': {}}

    def journal_save():
        path = backup / 'result.json'
        temporary = backup / '.result.tmp'
        temporary.write_text(json.dumps(journal, indent=2) + '\n')
        temporary.chmod(0o600)
        os.replace(temporary, path)

    def check(relative):
        path = safe_path(root, relative)
        expected = plan['files'].get(relative)
        if expected is None:
            if path.exists():
                raise ValueError(f'Unexpected occupied path: {path}')
        elif list(_signature(path.lstat())) != expected:
            raise ValueError(f'File changed before publication: {path}')

    try:
        journal_save()
        for relative in sorted(touched):
            check(relative)
            if relative in plan['files']:
                data = _read(safe_path(root, relative))
                destination = backup / relative
                destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with open(destination, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
                    handle.write(data)
                    handle.flush()
                    os.fsync(handle.fileno())
                if _sha(_read(destination)) != _sha(data):
                    raise ValueError('Launcher/XML backup verification failed')
                journal['originals'][relative] = _sha(data)
        if any(action['retire'] for action in plan['actions']):
            journal['recycled'] = recycle_retired(plan, backup, recycle)
        journal['status'] = 'publishing'
        journal_save()
        current_files, _, _, _ = _inventory(root)
        if current_files != plan['files']:
            raise ValueError('ScummVM files changed during backup; no launchers were published')
        for action in plan['actions']:
            relative = action['launcher']
            path = safe_path(root, relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            data = action['contents'].encode()
            check(relative)
            fd, temporary = tempfile.mkstemp(prefix='.scummvm-', dir=path.parent)
            try:
                with os.fdopen(fd, 'wb') as handle:
                    handle.write(data)
                    handle.flush()
                    os.fchmod(handle.fileno(), 0o644)
                    os.fsync(handle.fileno())
                if relative in plan['files']:
                    check(relative)
                    os.replace(temporary, path)
                else:
                    os.link(temporary, path)
                if _sha(_read(path)) != _sha(data):
                    raise ValueError('Published launcher verification failed')
            finally:
                Path(temporary).unlink(missing_ok=True)
            journal['completed'].append(relative)
            journal_save()
        check('gamelist.xml')
        current_files, _, _, _ = _inventory(root)
        if ({p: sig for p, sig in current_files.items() if p not in touched}
                != {p: sig for p, sig in plan['files'].items() if p not in touched}):
            raise ValueError('Game data changed during publication; old launchers are preserved')
        write_gamelist(root / 'gamelist.xml', xml, expected=original)
        manifest_path = safe_path(root, MANIFEST)
        check(MANIFEST)
        fd, temporary = tempfile.mkstemp(prefix='.scummvm-manifest-', dir=root)
        try:
            with os.fdopen(fd, 'w') as handle:
                json.dump(plan['manifest'], handle, indent=2)
                handle.write('\n')
                handle.flush()
                os.fsync(handle.fileno())
            if MANIFEST in plan['files']:
                os.replace(temporary, manifest_path)
            else:
                os.link(temporary, manifest_path)
        finally:
            Path(temporary).unlink(missing_ok=True)
        for relative in sorted({p for a in plan['actions'] for p in a['retire']}):
            check(relative)
            if _sha(_read(safe_path(root, relative))) != journal['originals'][relative]:
                raise ValueError('Retired launcher changed; original preserved')
            safe_path(root, relative).unlink()
            journal['completed'].append('retired:' + relative)
            journal_save()
        journal['status'] = 'complete'
        journal_save()
    except Exception as error:
        journal.update(status='partial', error=str(error))
        journal_save()
        raise
    progress(f'Launchers and XML consolidated; originals and journal: {backup}')


def run_consolidation(args, *, recycle: Path | None = None):
    if args.plan:
        if any((args.target, args.report, args.format, args.device_root, args.conflicts)):
            raise ValueError('--plan cannot be combined with preview options')
        plan_path = Path(args.plan).expanduser()
        if plan_path.is_symlink() or not plan_path.is_file():
            raise ValueError('Provide a regular saved ScummVM plan')
        plan = json.loads(plan_path.read_text())
        if args.execute:
            apply_plan(plan, binary=args.scummvm, recycle=recycle)
        else:
            if plan.get('schema') != SCHEMA:
                raise ValueError('Unsupported ScummVM plan')
            fresh = build_plan(Path(plan['root']), binary=args.scummvm, format=plan['format'],
                               device_root=plan['device_root'], conflicts=plan['conflicts'])
            if _plan_state(fresh) != _plan_state(plan):
                raise ValueError('ScummVM plan is stale or edited; regenerate it')
            print('Plan revalidated. Add --execute to apply launcher/XML changes.')
    else:
        if args.execute or not args.target or not args.report:
            raise ValueError('Preview requires --target and --report; execution requires --plan and --execute')
        plan = build_plan(Path(args.target), binary=args.scummvm, format=args.format or 'libretro',
                          device_root=args.device_root, conflicts=args.conflicts or 'review')
        save_plan(Path(args.report), plan)
        print(f'Plan saved: {args.report}')
