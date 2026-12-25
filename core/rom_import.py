"""Payload-based cartridge consolidation plans and explicitly selected safe imports.

ROM readability is not a verified commercial dump identity. Only zero-filled
master payloads are eligible for automated replacement; other differences stay
for review. Device files, XML and metadata are never modified here.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

from core.device_reconcile import MAX_ROM_BYTES, rom_digest, digest, rom_payload
from core.media import MEDIA_FOLDERS, safe_path
from core.payload_cache import PayloadHashCache, default_cache_path
from core.cartridge_payload import raw_extensions, read_payload, payload_digest as cartridge_digest, payload_size as cartridge_size

SCHEMA = 'gba-rom-import-v1'
CARTRIDGE_SCHEMA = 'cartridge-rom-import-v2'
SUPPORTED = {'.zip', '.gba'}
ARCHIVES = SUPPORTED | {'.7z', '.rar', '.gz'}


def fingerprint(path: Path) -> list[int]:
    observed = path.lstat()
    return [observed.st_dev, observed.st_ino, observed.st_size,
            observed.st_mtime_ns, observed.st_ctime_ns, observed.st_mode]


def checked(path: Path) -> Path:
    path = path.expanduser().absolute()
    safe_path(Path(path.anchor), path.relative_to(path.anchor).as_posix())
    return path


def separate(source: Path, target: Path) -> None:
    if source == target or source in target.parents or target in source.parents:
        raise ValueError('Incoming and master roots must be separate, non-nested directories')
    if not source.is_dir() or not target.is_dir():
        raise ValueError('Incoming and master roots must both exist')


def zero_digest(size: int) -> str:
    result = hashlib.sha256()
    block = bytes(1024 * 1024)
    while size:
        chunk = min(size, len(block))
        result.update(block[:chunk])
        size -= chunk
    return result.hexdigest()


def payload_size(path: Path) -> int:
    if path.suffix.lower() == '.gba':
        size = path.stat().st_size
    else:
        with zipfile.ZipFile(path) as archive:
            members = [m for m in archive.infolist()
                       if not m.is_dir() and Path(m.filename).suffix.lower() == '.gba']
            if len(members) != 1:
                raise ValueError('ZIP must contain exactly one GBA payload')
            size = members[0].file_size
    if not 0 < size <= MAX_ROM_BYTES:
        raise ValueError('GBA payload is empty or exceeds 64 MiB')
    return size


def observe(root: Path, cache: PayloadHashCache, *, extensions: frozenset[str] | None = None,
            progress=print) -> list[dict]:
    supported = extensions | {'.zip'} if extensions else SUPPORTED
    archives = supported | {'.7z', '.rar', '.gz'}
    files = []
    def walk_error(error):
        raise error
    # Do not follow directory symlinks or enter media/personal/hidden folders.
    for directory, folders, names in os.walk(root, followlinks=False, onerror=walk_error):
        folders[:] = sorted(name for name in folders if not name.startswith('.') and
                            name not in MEDIA_FOLDERS and name.lower() not in
                            {'saves', 'savestates', 'states', 'bios', 'backup'})
        for name in folders[:]:
            path = Path(directory) / name
            if path.is_symlink():
                raise ValueError(f'Symlink directory requires review: {path}')
        files.extend(Path(directory) / name for name in sorted(names)
                     if not name.startswith('.') and Path(name).suffix.lower() in archives)
    rows = []
    zero_hashes = {}
    progress(f'Checking {root}: {len(files)} ROM/archive files', flush=True)
    for number, path in enumerate(files, 1):
        row = {'path': path.relative_to(root).as_posix()}
        try:
            safe_path(root, row['path'])
            row['fingerprint'] = fingerprint(path)
            if path.suffix.lower() not in supported:
                row['status'] = 'unsupported'
            elif not path.is_file():
                raise ValueError('Not a regular file')
            else:
                if extensions:
                    version = 'cartridge-v2:' + ','.join(sorted(extensions))
                    checksum = cache.digest(path, lambda p: cartridge_digest(p, extensions), version=version)
                    size = cache.payload_size(path, lambda p: cartridge_size(p, extensions))
                else:
                    checksum = cache.digest(path, rom_digest)
                    size = cache.payload_size(path, payload_size)
                if fingerprint(path) != row['fingerprint']:
                    raise ValueError('File changed during observation')
                if size not in zero_hashes:
                    zero_hashes[size] = zero_digest(size)
                row.update(payload_sha256=checksum, payload_bytes=size,
                           status='zero_filled' if checksum == zero_hashes[size] else 'readable')
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as error:
            row.update(status='unreadable', error=str(error))
        rows.append(row)
        if number == 1 or number % 100 == 0 or number == len(files):
            progress(f'  payloads {number}/{len(files)}', flush=True)
    return rows


def association_key(path: str) -> str:
    return Path(path).with_suffix('').as_posix().casefold()


def audit(source: Path, target: Path, *, cache_path: Path | None = None,
          rehash: bool = False, system: str = 'gba', extensions=None, progress=print) -> dict:
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', system) or (system != 'gba' and extensions is None):
        raise ValueError('Provide one canonical cartridge system and its raw extensions')
    extensions = raw_extensions(extensions) if extensions is not None else None
    source, target = checked(source), checked(target)
    separate(source, target)
    if cache_path is not None:
        cache_path = checked(cache_path)
        if any(root == cache_path or root in cache_path.parents for root in (source, target)):
            raise ValueError('Hash cache must be outside both ROM folders')
    with PayloadHashCache(cache_path, rehash=rehash) as cache:
        incoming = observe(source, cache, extensions=extensions, progress=progress)
        master = observe(target, cache, extensions=extensions, progress=progress)
        cache_summary = cache.summary()
    by_hash, by_name = defaultdict(list), defaultdict(list)
    for row in master:
        by_name[association_key(row['path'])].append(row)
        if row['status'] == 'readable':
            by_hash[row['payload_sha256']].append(row)
    actions = []
    for row in incoming:
        action = {'source': row['path'], 'source_fingerprint': row.get('fingerprint'),
                  'payload_sha256': row.get('payload_sha256'), 'payload_bytes': row.get('payload_bytes')}
        peers = by_name[association_key(row['path'])]
        if row['status'] != 'readable':
            action.update(action='review_source', reason=row.get('error', row['status']))
        elif len(peers) == 1 and peers[0]['status'] == 'zero_filled':
            peer = peers[0]
            action.update(action='recover_zero_filled', target=peer['path'],
                          target_fingerprint=peer['fingerprint'], target_payload_sha256=peer['payload_sha256'])
        elif by_hash[row['payload_sha256']]:
            action.update(action='identical', target=by_hash[row['payload_sha256']][0]['path'])
        elif peers:
            action.update(action='review_difference', targets=[p['path'] for p in peers],
                          reason='Different payload, unreadable/unsupported master, or ambiguous name association')
        else:
            # Case-insensitive collisions are handled by the association index.
            action.update(action='add_missing', target=row['path'])
        actions.append(action)
    # Prefer repairing an existing zero-filled master entry over adding the same
    # payload under another incoming filename. All recovery entries remain explicit.
    scheduled_hashes = {a['payload_sha256'] for a in actions if a['action'] == 'recover_zero_filled'}
    for action in actions:
        if action['action'] == 'add_missing':
            if action['payload_sha256'] in scheduled_hashes:
                action.update(action='duplicate_incoming', reason='Same payload already proposed from another incoming file')
                action.pop('target', None)
            else:
                scheduled_hashes.add(action['payload_sha256'])
    return {'schema': CARTRIDGE_SCHEMA if extensions else SCHEMA, 'system': system,
            **({'extensions': sorted(extensions)} if extensions else {}),
            'source': str(source), 'target': str(target),
            'incoming': incoming, 'master': master, 'actions': actions,
            'counts': dict(Counter(row['action'] for row in actions)), 'hash_cache': cache_summary}


def save_new(path: Path, value: dict) -> None:
    path = checked(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'x', opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
        json.dump(value, handle, indent=2)
        handle.write('\n')
        handle.flush()
        os.fsync(handle.fileno())


def show(plan: dict) -> None:
    print(f"{plan['system'].upper()} consolidation plan — source/card files are never modified", flush=True)
    labels = [('identical', 'Identical payloads — no ROM import'),
              ('add_missing', 'New payloads — proposed additions'),
              ('recover_zero_filled', 'Zero-filled master copies — proposed recovery'),
              ('duplicate_incoming', 'Duplicate incoming payloads — no extra copy'),
              ('review_difference', 'Different/uncertain copies — left unchanged'),
              ('review_source', 'Incoming errors/unsupported/zero-filled — left unchanged')]
    for key, label in labels:
        print(f"  {plan['counts'].get(key, 0):5,d}  {label}")
    master_issues = [r for r in plan['master'] if r['status'] != 'readable']
    issue_counts = ', '.join(f'{key}={value}' for key, value in sorted(Counter(r['status'] for r in master_issues).items()))
    print(f"Master payload issues (including NAS-only files): {len(master_issues)}" +
          (f' ({issue_counts})' if issue_counts else ''))
    print(f"Hash cache: {plan['hash_cache']['hits']} reused; {plan['hash_cache']['hashed']} calculated")
    review = [a for a in plan['actions'] if a['action'].startswith('review')]
    if review:
        print('First review items (all are left unchanged):')
        for row in review[:15]:
            print(f"  {row['source']}: {row['reason']}")
        if len(review) > 15:
            print(f'  ... {len(review) - 15} more in the saved plan')


def apply(plan: dict, *, recycle: Path, result: Path, add_missing: bool = False,
          recover_zero_filled: bool = False, cache_path: Path | None = None, progress=print) -> dict:
    """Validate a saved plan, stage verified copies, and journal every publication."""
    if not isinstance(plan, dict) or plan.get('schema') not in (SCHEMA, CARTRIDGE_SCHEMA):
        raise ValueError('Not a cartridge ROM import plan')
    system = plan.get('system')
    if not isinstance(system, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', system):
        raise ValueError('Invalid cartridge system in plan')
    if plan['schema'] == SCHEMA and system != 'gba':
        raise ValueError('Legacy GBA plans must use system gba')
    extensions = raw_extensions(plan.get('extensions')) if plan['schema'] == CARTRIDGE_SCHEMA else None
    verify_digest = (lambda p: cartridge_digest(p, extensions)) if extensions else rom_digest
    if not add_missing and not recover_zero_filled:
        raise ValueError('Choose --add-missing and/or --recover-zero-filled with --execute')
    if any(not isinstance(plan.get(key), kind) for key, kind in
           (('source', str), ('target', str), ('incoming', list), ('master', list), ('actions', list))):
        raise ValueError('Incomplete ROM import plan; generate a new preview')
    source, target = checked(Path(plan['source'])), checked(Path(plan['target']))
    separate(source, target)
    recycle, result = checked(recycle), checked(result)
    if any(root == result or root in result.parents for root in (source, target)):
        raise ValueError('Execution result must be outside both ROM folders')
    if any(root == recycle or root in recycle.parents or recycle in root.parents for root in (source, target)):
        raise ValueError('Recycle bin must be separate from both ROM folders')
    # Rebuild the entire classification from observed files. Refuse edited or stale
    # actions, including a new master duplicate added since the preview.
    current = audit(source, target, cache_path=cache_path or default_cache_path(),
                    system=system, extensions=extensions, progress=progress)
    for key in ('incoming', 'master', 'actions'):
        if current[key] != plan[key]:
            raise ValueError('Plan is stale or edited; generate a new preview before applying')
    selected = [a for a in plan['actions'] if
                (add_missing and a['action'] == 'add_missing') or
                (recover_zero_filled and a['action'] == 'recover_zero_filled')]
    record = {'schema': plan['schema'], 'system': system, 'status': 'preparing', 'source': str(source), 'target': str(target),
              'operations': [dict(a, status='pending') for a in selected]}
    save_new(result, record)

    def journal():
        descriptor, temporary = tempfile.mkstemp(prefix='.rom-import-result-', dir=result.parent)
        try:
            with os.fdopen(descriptor, 'w') as handle:
                json.dump(record, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, result)
        finally:
            Path(temporary).unlink(missing_ok=True)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    try:
        # Stage all incoming files and fully read the staged payloads BEFORE any
        # master replacement. Temporary files remain inside a disposable directory.
        with tempfile.TemporaryDirectory(prefix='.curator-import-', dir=target) as temporary:
            stage = Path(temporary)
            for number, row in enumerate(record['operations'], 1):
                origin = safe_path(source, row['source'])
                suffix = Path(row['target']).suffix if row['action'] == 'recover_zero_filled' else origin.suffix
                staged = stage / f"{number}{suffix}"
                if fingerprint(origin) != row['source_fingerprint']:
                    raise ValueError(f'Incoming ROM changed: {origin}')
                if (origin.suffix.lower() == '.zip') == (suffix.lower() == '.zip'):
                    shutil.copyfile(origin, staged)
                else:
                    # Recovery keeps the master's representation: never put ZIP
                    # bytes under a raw ROM extension, or raw bytes under .zip.
                    if extensions:
                        data = read_payload(origin, extensions)
                    else:
                        with rom_payload(origin) as handle:
                            data = handle.read(MAX_ROM_BYTES + 1)
                    if suffix.lower() == '.zip':
                        with zipfile.ZipFile(staged, 'w', zipfile.ZIP_DEFLATED) as archive:
                            archive.writestr(Path(row['target']).stem + origin.suffix.lower(), data)
                    else:
                        staged.write_bytes(data)
                with staged.open('rb') as verified_file:
                    os.fsync(verified_file.fileno())
                if verify_digest(staged) != row['payload_sha256'] or fingerprint(origin) != row['source_fingerprint']:
                    raise ValueError(f'Incoming copy verification failed: {origin}')
                row['staged'] = str(staged)
                progress(f"Staged {number}/{len(selected)}: {row['source']}", flush=True)
            record['status'] = 'applying'
            journal()
            for row in record['operations']:
                destination = safe_path(target, row['target'])
                destination.parent.mkdir(parents=True, exist_ok=True)
                staged = Path(row['staged'])
                if row['action'] == 'add_missing':
                    # Atomic no-clobber publication, including on the same NFS FS.
                    os.link(staged, destination)
                else:
                    if fingerprint(destination) != row['target_fingerprint']:
                        raise ValueError(f'Master ROM changed: {destination}')
                    if verify_digest(destination) != row['target_payload_sha256']:
                        raise ValueError(f'Master payload changed: {destination}')
                    backup = safe_path(recycle, f"rom-import-{stamp}/{system}/{row['target']}")
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    checksum = digest(destination)
                    with backup.open('xb') as output, destination.open('rb') as incoming:
                        shutil.copyfileobj(incoming, output)
                        output.flush()
                        os.fsync(output.fileno())
                    if digest(backup) != checksum or fingerprint(destination) != row['target_fingerprint']:
                        raise ValueError(f'Recycle backup verification failed: {destination}')
                    row['recycled_to'] = str(backup)
                    journal()
                    os.replace(staged, destination)
                row['status'] = 'complete'
                journal()
                progress(f"Imported {row['action']}: {row['target']}", flush=True)
        record['status'] = 'complete'
    except Exception as error:
        record.update(status='partial', error=str(error))
        journal()
        raise
    journal()
    return record


def cartridge_mapping(mappings: dict, system: str) -> tuple[str, frozenset[str]]:
    """Use declared cartridge formats, refusing disc/folder/undeclared systems."""
    if not isinstance(system, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', system):
        raise ValueError('Choose one canonical cartridge system per plan')
    mapping = mappings.get(system)
    if not isinstance(mapping, dict) or mapping.get('folder_based') or not mapping.get('extensions'):
        raise ValueError(f'{system}: import roms requires one cartridge system with declared raw extensions')
    extensions = raw_extensions(mapping['extensions'])
    folder = mapping.get('nas', system)
    if not isinstance(folder, str) or not folder:
        raise ValueError('Invalid mapped NAS folder')
    return folder, extensions


def run_import(config: dict, args, *, mappings: dict) -> bool:
    """CLI entry: source and target are ROM roots, never individual system dirs."""
    if args.plan:
        if any((args.source, args.target, args.systems, args.report, args.rehash, args.no_hash_cache)):
            raise ValueError('--plan cannot be combined with preview source/scope/report/hash options')
        plan = json.loads(Path(args.plan).read_text())
        if not isinstance(plan, dict) or plan.get('schema') not in (SCHEMA, CARTRIDGE_SCHEMA):
            raise ValueError('Provide a plan created by import roms, not a metadata report')
        if plan['schema'] == CARTRIDGE_SCHEMA:
            _, extensions = cartridge_mapping(mappings, plan.get('system', ''))
            if raw_extensions(plan.get('extensions')) != extensions:
                raise ValueError('Plan extensions differ from current system mapping; regenerate the preview')
        show(plan)
        if args.execute:
            result = Path(args.result) if args.result else Path(args.plan).with_name(
                Path(args.plan).stem + '-applied-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
            apply(plan, recycle=Path(config['paths']['recycle_bin']), result=result,
                  add_missing=args.add_missing, recover_zero_filled=args.recover_zero_filled,
                  cache_path=Path(config['paths'].get('payload_hash_cache', default_cache_path())))
            print(f'Execution result: {result}')
        elif args.add_missing or args.recover_zero_filled or args.result:
            raise ValueError('Action selection/result options require --plan and --execute')
        return True
    if args.execute or args.add_missing or args.recover_zero_filled or args.result:
        raise ValueError('Execution requires a saved --plan and explicit action selection')
    if not args.source or not args.systems or not args.report:
        raise ValueError('Preview requires --source DEVICE_ROM_ROOT --systems SYSTEM --report NEW_PLAN.json')
    system = args.systems
    folder, extensions = cartridge_mapping(mappings, system)
    source_root = checked(Path(args.source))
    target_root = checked(Path(args.target or config['paths']['roms']))
    separate(source_root, target_root)
    source, target = safe_path(source_root, folder), safe_path(target_root, folder)
    report = checked(Path(args.report))
    if report.exists():
        raise ValueError(f'Report already exists: {report}')
    if any(root == report or root in report.parents for root in (source_root, target_root)):
        raise ValueError('Preview report must be outside both ROM roots')
    cache = None if args.no_hash_cache else Path(config['paths'].get('payload_hash_cache', default_cache_path()))
    plan = audit(source, target, cache_path=cache, rehash=args.rehash,
                 system=system, extensions=extensions)
    save_new(report, plan)
    show(plan)
    print(f'Plan: {report}')
    print('Apply selected actions with: import roms --plan PATH --add-missing --recover-zero-filled --execute')
    return True
