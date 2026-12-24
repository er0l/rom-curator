"""Master catalog: additive SQLite observations, local metadata and file identities.

Scanning never edits library files. A system is published only after its complete
walk and XML inspection succeed; missing observations are retained, not deleted.
ROMM/MAME tables and device decisions are independent of rebuilding observations.
"""

from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import stat
from time import monotonic, time
import uuid
import xml.etree.ElementTree as ET

from core.database import InventoryDatabase
from core.device_reconcile import MEDIA_FIELDS, PERSONAL_FIELDS, normalize_text
from core.inventory import _handle_record, _load_excluded_extensions
from core.media import MEDIA_FOLDERS, path_key, read_gamelist, safe_path, valid_media
from core.parser import parse_filename
from core.rom_identity import components
from core.scanner import ScannedFile

SCHEMA_VERSION = '1'
HASH_ALGORITHM = 'sha256-file-v1'
PERSONAL_DIRS = {'saves', 'savestates', 'savegames', 'screenshots-user'}
PERSONAL_EXTENSIONS = {'.sav', '.srm', '.state', '.rtc'}
MEDIA_EXTENSIONS = {'.png': 'image', '.jpg': 'image', '.jpeg': 'image', '.webp': 'image',
                    '.gif': 'image', '.mp4': 'video', '.avi': 'video', '.mkv': 'video',
                    '.mov': 'video', '.pdf': 'manual'}

SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS catalog_runs (
 id INTEGER PRIMARY KEY, mode TEXT, started_at TEXT, finished_at TEXT,
 status TEXT, scope_json TEXT, summary_json TEXT);
CREATE TABLE IF NOT EXISTS catalog_systems (
 system TEXT PRIMARY KEY, nas_path TEXT, folder_based INTEGER,
 status TEXT, last_run INTEGER);
CREATE TABLE IF NOT EXISTS catalog_files (
 path TEXT PRIMARY KEY, system TEXT, kind TEXT, size INTEGER,
 mtime_ns INTEGER, ctime_ns INTEGER, device INTEGER, inode INTEGER,
 fingerprint TEXT, status TEXT, first_run INTEGER, last_run INTEGER,
 sha256 TEXT, hash_fingerprint TEXT, hash_algorithm TEXT);
CREATE INDEX IF NOT EXISTS catalog_files_system ON catalog_files(system,status);
CREATE TABLE IF NOT EXISTS catalog_games (
 system TEXT, path TEXT, kind TEXT, origin TEXT, status TEXT,
 parsed_json TEXT, identity_status TEXT, manifest_sha256 TEXT, last_run INTEGER,
 PRIMARY KEY(system,path));
CREATE TABLE IF NOT EXISTS catalog_game_files (
 system TEXT, game_path TEXT, file_path TEXT, role TEXT,
 PRIMARY KEY(system,game_path,file_path));
CREATE INDEX IF NOT EXISTS catalog_game_file_lookup ON catalog_game_files(file_path);
CREATE TABLE IF NOT EXISTS catalog_xml (
 system TEXT, source_path TEXT, sha256 TEXT, fingerprint TEXT,
 sanitized_xml TEXT, run_id INTEGER,
 PRIMARY KEY(system,source_path,sha256));
CREATE TABLE IF NOT EXISTS catalog_metadata (
 system TEXT, game_path TEXT, field TEXT, value TEXT, source_path TEXT,
 source_sha256 TEXT, validation TEXT, current INTEGER, run_id INTEGER,
 PRIMARY KEY(system,game_path,field,source_path,source_sha256));
CREATE TABLE IF NOT EXISTS catalog_media (
 system TEXT, game_path TEXT, field TEXT, source_path TEXT,
 value TEXT, asset_path TEXT, status TEXT, current INTEGER, run_id INTEGER,
 PRIMARY KEY(system,game_path,field,source_path));
CREATE INDEX IF NOT EXISTS catalog_media_asset_lookup ON catalog_media(asset_path,current);
CREATE TABLE IF NOT EXISTS catalog_issues (
 id INTEGER PRIMARY KEY, run_id INTEGER, system TEXT, path TEXT,
 kind TEXT, message TEXT);
CREATE INDEX IF NOT EXISTS catalog_issue_run_lookup ON catalog_issues(run_id,system);
CREATE TABLE IF NOT EXISTS catalog_hashes (
 id INTEGER PRIMARY KEY, run_id INTEGER, path TEXT, fingerprint TEXT,
 algorithm TEXT, sha256 TEXT, verified_at TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def fingerprint(path: Path) -> tuple[str, os.stat_result]:
    value = path.lstat()
    if not stat.S_ISREG(value.st_mode):
        raise ValueError(f'Not a regular non-symlink file: {path}')
    return json.dumps([value.st_dev, value.st_ino, value.st_size,
                       value.st_mtime_ns, value.st_ctime_ns]), value


def _personal(path: Path) -> bool:
    return bool(set(p.casefold() for p in path.parts) & PERSONAL_DIRS) or path.suffix.lower() in PERSONAL_EXTENSIONS


def _issue(c, run, system, path, kind, message):
    c.execute('INSERT INTO catalog_issues(run_id,system,path,kind,message) VALUES(?,?,?,?,?)',
              (run, system, str(path), kind, str(message)))


@contextmanager
def _catalog_lock(database):
    lock = database.with_name(database.name + '.catalog.lock')
    created = False
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        created = True
    except FileExistsError:
        try:
            descriptor = os.open(lock, os.O_RDWR | os.O_NOFOLLOW)
        except PermissionError as exc:
            raise ValueError(f'Catalog lock is not writable: {lock}. On the NAS, match its owner/group '
                             'to the database and grant that owner/group write access; do not delete an active lock.') from exc
    try:
        if created and database.exists():
            owner = database.stat()
            # Root-run NAS scans must not leave a private root-owned lock beside
            # a user-owned catalog used from a laptop. Preserve group access too.
            if os.geteuid() == 0:
                os.fchown(descriptor, owner.st_uid, owner.st_gid)
            os.fchmod(descriptor, 0o600 | (stat.S_IMODE(owner.st_mode) & 0o060))
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError('Another catalog scan/update/verify is running') from exc
        yield
    finally:
        os.close(descriptor)


def _initialize(db: InventoryDatabase, root: Path):
    db.initialize()
    c = db.connection
    c.executescript(SCHEMA)
    version = c.execute("SELECT value FROM catalog_meta WHERE key='schema_version'").fetchone()
    if version and version[0] != SCHEMA_VERSION:
        raise ValueError('Unsupported master catalog version')
    prior = c.execute("SELECT value FROM catalog_meta WHERE key='master_root'").fetchone()
    if prior and prior[0] != str(root):
        raise ValueError(f'Catalog belongs to {prior[0]}; changing the master root requires explicit migration')
    for key, value in [('schema_version', SCHEMA_VERSION), ('master_root', str(root)),
                       ('library_id', str(uuid.uuid4()))]:
        c.execute('INSERT OR IGNORE INTO catalog_meta VALUES(?,?)', (key, value))
    c.commit()


def _walk(root: Path, nas: Path, system: str, mappings: dict, excluded: frozenset,
          progress, *, verbose=False, issue=lambda *args: None) -> dict:
    children = [str(meta['nas']) for key, meta in mappings.items()
                if key != system and str(meta['nas']).startswith(nas.relative_to(root).as_posix() + '/')]
    files = {}
    last = monotonic()
    def fail(error):
        raise error
    for directory, dirs, names in os.walk(nas, followlinks=False, onerror=fail):
        for name in list(dirs):
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            if name.startswith('.') or name.casefold() in PERSONAL_DIRS or relative in children:
                dirs.remove(name)
            elif path.is_symlink():
                issue(path, 'symlink_unmanaged', 'Symlink directory was not followed')
                dirs.remove(name)
        for name in sorted(names):
            if name.startswith('.') or name in ('Thumbs.db', 'desktop.ini'):
                continue
            path = Path(directory) / name
            local = path.relative_to(nas)
            if _personal(local):
                continue
            if path.is_symlink():
                issue(path, 'symlink_unmanaged', 'Symlink file was not followed')
                continue
            fp, observed = fingerprint(safe_path(root, path.relative_to(root).as_posix()))
            kind = ('gamelist' if name == 'gamelist.xml' else
                    MEDIA_EXTENSIONS.get(path.suffix.lower(), 'media') if local.parts[0] in MEDIA_FOLDERS else
                    'auxiliary' if path.suffix.lower().lstrip('.') in excluded else 'rom')
            files[path.relative_to(root).as_posix()] = {'path': path, 'kind': kind, 'fp': fp, 'stat': observed}
            if verbose or monotonic() - last >= 3:
                progress(f'{system}: observed {len(files):,} files' + (f' — {local}' if verbose else ''), flush=True)
                last = monotonic()
    return files


def _xml_sources(root, nas, mappings):
    bases = {nas}
    for meta in mappings.values():
        parent = safe_path(root, str(meta['nas']))
        if nas.is_relative_to(parent):
            bases.add(parent)
    return [safe_path(base, 'gamelist.xml') for base in sorted(bases) if safe_path(base, 'gamelist.xml').is_file()]


def _xml(c, run, system, xml, root, update):
    source = xml.relative_to(root).as_posix()
    fp, observed = fingerprint(xml)
    if observed.st_size > 64 * 1024 * 1024:
        raise ValueError(f'Gamelist exceeds 64 MiB inspection limit: {xml}')
    cached = c.execute('SELECT sha256,sanitized_xml FROM catalog_xml WHERE system=? AND source_path=? AND fingerprint=? ORDER BY run_id DESC LIMIT 1',
                       (system, source, fp)).fetchone() if update else None
    if cached:
        return ET.fromstring(cached['sanitized_xml']), cached['sha256'], source
    data = xml.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    tree = read_gamelist(xml)
    if fp != fingerprint(xml)[0]:
        raise ValueError(f'Gamelist changed during inspection: {xml}')
    for parent in tree.iter():
        for element in list(parent):
            if element.tag in PERSONAL_FIELDS:
                parent.remove(element)
    sanitized = ET.tostring(tree, encoding='unicode')
    c.execute('INSERT OR REPLACE INTO catalog_xml VALUES(?,?,?,?,?,?)',
              (system, source, digest, fp, sanitized, run))
    return tree, digest, source


def _system(db, run, system, meta, root, mappings, excluded, *, update, progress, verbose):
    c = db.connection
    nas = safe_path(root, str(meta['nas']))
    files = _walk(root, nas, system, mappings, excluded, progress, verbose=verbose,
                  issue=lambda path, kind, message: _issue(c, run, system, path, kind, message))
    previous = {r['path']: r['fingerprint'] for r in c.execute('SELECT path,fingerprint FROM catalog_files WHERE system=?', (system,))}
    media_cache = {(r['asset_path'], r['field']): r['status'] for r in c.execute(
        'SELECT asset_path,field,status FROM catalog_media WHERE system=? AND current=1', (system,))} if update else {}
    games, xml_entries, media_paths = {}, [], set()
    metadata_errors = 0
    last_progress = monotonic()
    for xml in _xml_sources(root, nas, mappings):
        try:
            tree, sha, source = _xml(c, run, system, xml, root, update)
        except (ET.ParseError, OSError, ValueError) as exc:
            metadata_errors += 1
            _issue(c, run, system, xml.relative_to(root), 'gamelist_unreadable', exc)
            progress(f'{system}: XML requires review; indexing files without importing that XML: {exc}', flush=True)
            continue
        seen = set()
        for element in tree.findall('game'):
            if monotonic() - last_progress >= 3:
                progress(f'{system}: inspecting XML; {len(xml_entries):,} game entries observed', flush=True)
                last_progress = monotonic()
            value = element.findtext('path')
            if not value:
                _issue(c, run, system, source, 'xml_missing_path', 'Game entry has no path')
                continue
            try:
                path = safe_path(xml.parent, path_key(value, xml.parent))
            except ValueError as exc:
                _issue(c, run, system, value, 'unsafe_game_reference', exc)
                continue
            if not path.is_relative_to(nas) or path == nas:
                continue
            owners = [key for key, m in mappings.items() if path.is_relative_to(root / str(m['nas']))]
            if owners and max(owners, key=lambda key: len(Path(str(mappings[key]['nas'])).parts)) != system:
                continue
            local = path.relative_to(nas)
            if _personal(local) or local.parts[0] in MEDIA_FOLDERS:
                continue
            key = path.relative_to(root).as_posix()
            if key in seen:
                _issue(c, run, system, key, 'duplicate_xml_path', 'Duplicate entries retained as candidates; not merged')
            seen.add(key)
            games[key] = {'path': path, 'origin': 'gamelist', 'element': element}
            xml_entries.append((key, element, source, sha, xml.parent))
            for field in MEDIA_FIELDS:
                value = (element.findtext(field) or '').strip()
                if value:
                    try:
                        asset = safe_path(xml.parent, path_key(value, xml.parent))
                        media_paths.add(asset.relative_to(root).as_posix())
                    except ValueError as exc:
                        _issue(c, run, system, value, 'unsafe_media_reference', exc)
    # XML entries are supplemented by on-disk games, including unlisted ROMs.
    if meta.get('folder_based'):
        for directory in nas.iterdir():
            if directory.is_dir() and not directory.name.startswith('.') and directory.name not in MEDIA_FOLDERS and directory.name.casefold() not in PERSONAL_DIRS:
                key = directory.relative_to(root).as_posix()
                if not any(p == key or p.startswith(key + '/') for p in games):
                    games[key] = {'path': directory, 'origin': 'filesystem'}
    else:
        for key, row in files.items():
            if row['kind'] == 'rom' and key not in media_paths:
                games.setdefault(key, {'path': row['path'], 'origin': 'filesystem'})
    memberships, consumed = {}, set()
    for key, game in games.items():
        path = game['path']
        identity = 'ready'
        parts = []
        if path.is_dir():
            parts = [f for f in files if f.startswith(key + '/') and f not in media_paths and files[f]['kind'] != 'gamelist']
        elif meta.get('folder_based') and len(path.relative_to(nas).parts) > 1:
            bundle = nas / path.relative_to(nas).parts[0]
            prefix = bundle.relative_to(root).as_posix() + '/'
            parts = [f for f in files if f.startswith(prefix) and f not in media_paths and files[f]['kind'] != 'gamelist']
        elif key in files:
            try:
                parts = [p.relative_to(root).as_posix() for _, p in components(path, nas)]
                consumed.update(p for p in parts if p != key)
            except (ValueError, OSError, UnicodeError) as exc:
                parts, identity = [key], 'unresolved'
                _issue(c, run, system, key, 'bundle_unresolved', exc)
        if any(part not in files for part in parts):
            identity = 'unresolved'
            _issue(c, run, system, key, 'bundle_excluded_component', 'A referenced component is outside the observed scope')
        if not parts:
            identity = 'missing'
            _issue(c, run, system, key, 'game_payload_missing', 'No observed payload files; no removal inferred')
        game['identity'] = identity
        memberships[key] = [part for part in parts if part in files and part not in media_paths]
    for key in list(games):
        if key in consumed and games[key]['origin'] == 'filesystem':
            del games[key]
            memberships.pop(key)
    # Distinguish game payload assets from scraper media, even for PNG/WAV data.
    for parts in memberships.values():
        for key in parts:
            files[key]['kind'] = 'rom_component'
    for key in media_paths:
        if key in files:
            files[key]['kind'] = MEDIA_EXTENSIONS.get(files[key]['path'].suffix.lower(), 'media')
    c.execute("UPDATE catalog_files SET status='missing' WHERE system=?", (system,))
    c.execute("UPDATE catalog_games SET status='missing' WHERE system=?", (system,))
    c.execute('UPDATE catalog_metadata SET current=0 WHERE system=?', (system,))
    c.execute('UPDATE catalog_media SET current=0 WHERE system=?', (system,))
    c.execute('DELETE FROM catalog_game_files WHERE system=?', (system,))
    legacy_keys = db.get_scan_keys(system=system)
    known = legacy_keys if update else {}
    observed_legacy = set()
    stamp = int(time())
    changed = 0
    for number, (key, row) in enumerate(files.items(), 1):
        if monotonic() - last_progress >= 3:
            progress(f'{system}: recording files {number:,}/{len(files):,}', flush=True)
            last_progress = monotonic()
        p, st = row['path'], row['stat']
        if row['fp'] != fingerprint(p)[0]:
            raise ValueError(f'File changed during inspection: {p}')
        changed += previous.get(key) != row['fp']
        c.execute('''INSERT INTO catalog_files(path,system,kind,size,mtime_ns,ctime_ns,device,inode,fingerprint,status,first_run,last_run)
                     VALUES(?,?,?,?,?,?,?,?,?,'present',?,?) ON CONFLICT(path) DO UPDATE SET
                     system=excluded.system,kind=excluded.kind,size=excluded.size,mtime_ns=excluded.mtime_ns,
                     ctime_ns=excluded.ctime_ns,device=excluded.device,inode=excluded.inode,
                     fingerprint=excluded.fingerprint,status='present',last_run=excluded.last_run''',
                  (key, system, row['kind'], st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_dev, st.st_ino, row['fp'], run, run))
        # Keep existing exporters/reporting usable during the catalog transition.
        if row['kind'] in ('rom', 'rom_component') and p.suffix.lower().lstrip('.') not in excluded:
            record = ScannedFile(system, p.name, p.suffix.lower().lstrip('.'), str(p), key,
                                 st.st_size, int(st.st_mtime), f'{st.st_size}:{int(st.st_mtime)}')
            _handle_record(db, record, known, update, stamp, 0, 0, 0)
            observed_legacy.add(str(p))
    stale = [(path,) for path in set(legacy_keys) - observed_legacy]
    c.executemany('DELETE FROM roms WHERE path=?', stale)
    c.executemany('DELETE FROM scan_state WHERE path=?', stale)
    for key, game in games.items():
        path = game['path']
        exists = key in files or (path.is_dir() and bool(memberships[key]))
        kind = 'directory' if path.is_dir() else 'file'
        parsed = vars(parse_filename(path.name))
        c.execute('''INSERT INTO catalog_games VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(system,path) DO UPDATE SET
                     kind=excluded.kind,origin=excluded.origin,status=excluded.status,parsed_json=excluded.parsed_json,
                     identity_status=excluded.identity_status,manifest_sha256=NULL,last_run=excluded.last_run''',
                  (system, key, kind, game['origin'], 'present' if exists else 'missing', json.dumps(parsed), game['identity'], None, run))
        c.executemany('INSERT INTO catalog_game_files VALUES(?,?,?,?)',
                      [(system, key, part, 'payload') for part in memberships[key]])
    for number, (key, element, source, sha, xml_root) in enumerate(xml_entries, 1):
        if monotonic() - last_progress >= 3:
            progress(f'{system}: recording metadata/media {number:,}/{len(xml_entries):,}', flush=True)
            last_progress = monotonic()
        for child in element:
            field, value = child.tag, (child.text or '').strip()
            if field == 'path' or field in PERSONAL_FIELDS or not value:
                continue
            if field in MEDIA_FIELDS:
                try:
                    asset = safe_path(xml_root, path_key(value, xml_root))
                    asset_key = asset.relative_to(root).as_posix()
                except ValueError:
                    c.execute('INSERT OR REPLACE INTO catalog_media VALUES(?,?,?,?,?,?,?,?,?)',
                              (system, key, field, source, value, None, 'unsafe', 1, run))
                    continue
                status = 'missing'
                if asset.is_file() and not _personal(asset.relative_to(root)):
                    cached_status = media_cache.get((asset_key, field))
                    if cached_status in ('linked', 'invalid') and asset_key in files and previous.get(asset_key) == files[asset_key]['fp']:
                        status = cached_status
                    else:
                        status = 'linked' if valid_media(asset, field) else 'invalid'
                c.execute('INSERT OR REPLACE INTO catalog_media VALUES(?,?,?,?,?,?,?,?,?)',
                          (system, key, field, source, value, asset_key, status, 1, run))
            else:
                validation = 'valid'
                try:
                    normalize_text(field, value)
                except ValueError:
                    validation = 'invalid'
                # Duplicate XML values remain distinct in the sanitized source
                # snapshot; the field table is a candidate, not a chosen merge.
                c.execute('INSERT OR REPLACE INTO catalog_metadata VALUES(?,?,?,?,?,?,?,?,?)',
                          (system, key, field, value, source, sha, validation, 1, run))
    c.execute('INSERT OR REPLACE INTO catalog_systems VALUES(?,?,?,?,?)',
              (system, str(meta['nas']), bool(meta.get('folder_based')), 'metadata_error' if metadata_errors else 'available', run))
    return {'files': len(files), 'changed': changed, 'unchanged': len(files) - changed,
            'game_entries': len(games), 'metadata_errors': metadata_errors}


def run_catalog(config: dict, *, systems=None, update=False, verbose=False, progress=print) -> dict:
    from core.workflows import configured, definitions
    config = configured(config)
    mappings, _ = definitions(config)
    root = Path(config['paths']['roms']).absolute()
    safe_path(Path(root.anchor), root.relative_to(root.anchor).as_posix())
    if not root.is_dir():
        raise ValueError(f'Master root unavailable: {root}; no missing files inferred')
    selected = list(dict.fromkeys(systems or mappings))
    unknown = set(selected) - mappings.keys()
    if unknown:
        raise ValueError('Unknown systems: ' + ', '.join(sorted(unknown)))
    selected = [s for s in selected if s != 'bios' and str(mappings[s]['nas']) != 'bios']
    if not selected:
        raise ValueError('No game systems selected; BIOS/firmware is outside this catalog scope')
    excluded = _load_excluded_extensions(config)
    database = Path(config['paths']['database'])
    database.parent.mkdir(parents=True, exist_ok=True)
    totals = Counter()
    with _catalog_lock(database), InventoryDatabase(database) as db:
        _initialize(db, root)
        c = db.connection
        run = c.execute('INSERT INTO catalog_runs(mode,started_at,status,scope_json) VALUES(?,?,?,?)',
                        ('update' if update else 'scan', now(), 'running', json.dumps(selected))).lastrowid
        c.commit()
        progress(f"Master catalog {'UPDATE' if update else 'SCAN'}: {root}\nSQLite: {database}\nROM payload hashing is separate: inventory verify", flush=True)
        try:
            if systems is None:
                configured_excludes = set((config.get('scan') or {}).get('exclude_system_folders', []))
                known = {Path(str(meta['nas'])).parts[0] for meta in mappings.values()}
                for path in root.iterdir():
                    if path.is_dir() and not path.name.startswith('.') and path.name not in known | configured_excludes | PERSONAL_DIRS:
                        _issue(c, run, None, path.name, 'unmapped_folder', 'Not scanned; assign a system mapping before importing')
                        totals['unmapped_folders'] += 1
                c.commit()
            for number, system in enumerate(selected, 1):
                meta = mappings[system]
                nas = safe_path(root, str(meta['nas']))
                if not nas.is_dir():
                    c.execute('INSERT OR REPLACE INTO catalog_systems VALUES(?,?,?,?,?)',
                              (system, str(meta['nas']), bool(meta.get('folder_based')), 'unavailable', run))
                    totals['unavailable_systems'] += 1
                    c.commit()
                    continue
                progress(f'{number}/{len(selected)} {system}: observing files, XML and media...', flush=True)
                c.execute('SAVEPOINT catalog_system')
                try:
                    summary = _system(db, run, system, meta, root, mappings, excluded,
                                      update=update, progress=progress, verbose=verbose)
                    c.execute('RELEASE catalog_system')
                    c.commit()
                    totals.update(summary)
                    totals['completed_systems'] += 1
                    progress(f"{system}: " + ', '.join(f'{k}={v:,}' for k, v in summary.items()), flush=True)
                except (OSError, ValueError, ET.ParseError) as exc:
                    c.execute('ROLLBACK TO catalog_system')
                    c.execute('RELEASE catalog_system')
                    _issue(c, run, system, str(meta['nas']), 'system_failed', exc)
                    c.execute('INSERT OR REPLACE INTO catalog_systems VALUES(?,?,?,?,?)',
                              (system, str(meta['nas']), bool(meta.get('folder_based')), 'error', run))
                    c.commit()
                    totals['failed_systems'] += 1
                    progress(f'{system}: ERROR — previous observations preserved: {exc}', flush=True)
            status = 'partial' if totals['failed_systems'] or totals['unmapped_folders'] or totals['metadata_errors'] else 'complete'
        except BaseException:
            c.rollback()
            c.execute('UPDATE catalog_runs SET status=?,finished_at=?,summary_json=? WHERE id=?',
                      ('interrupted', now(), json.dumps(totals), run))
            c.commit()
            raise
        c.execute('UPDATE catalog_runs SET status=?,finished_at=?,summary_json=? WHERE id=?',
                  (status, now(), json.dumps(totals), run))
        c.commit()
    progress(f'Catalog run {run}: {status}; ' + ', '.join(f'{k}={v:,}' for k, v in totals.items()), flush=True)
    return {'run_id': run, 'status': status, **totals}


def catalog_report(config: dict, systems=None, *, progress=print) -> dict:
    from core.workflows import configured
    config = configured(config)
    database = Path(config['paths']['database'])
    if not database.is_file():
        raise ValueError('Catalog not created; run inventory scan')
    with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as c:
        c.row_factory = sqlite3.Row
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='catalog_files'").fetchone():
            raise ValueError('Master catalog not built yet; run inventory scan (legacy inventory is preserved)')
        scope = ' WHERE system IN (' + ','.join('?' for _ in systems) + ')' if systems else ''
        args = systems or []
        rows = c.execute('SELECT system,kind,status,count(*) n,sum(size) bytes FROM catalog_files' + scope + ' GROUP BY system,kind,status', args).fetchall()
        totals = Counter()
        system_totals = {}
        for row in rows:
            counts = system_totals.setdefault(row['system'], Counter())
            if row['status'] == 'present':
                totals['files'] += row['n']
                totals['bytes'] += row['bytes'] or 0
                totals[row['kind']] += row['n']
                counts['files'] += row['n']
                counts['bytes'] += row['bytes'] or 0
                counts[row['kind']] += row['n']
            else:
                totals['missing_files'] += row['n']
                counts['missing_files'] += row['n']
        for row in c.execute('SELECT system,status,count(*) n FROM catalog_games' + scope + ' GROUP BY system,status', args):
            key = 'game_entries_' + row['status']
            totals[key] += row['n']
            system_totals.setdefault(row['system'], Counter())[key] += row['n']
        clause = scope + (' AND ' if scope else ' WHERE ')
        totals['verified_file_hashes'] = c.execute('SELECT count(*) FROM catalog_files' + clause + "status='present' AND sha256 IS NOT NULL AND hash_fingerprint=fingerprint AND hash_algorithm=?", [*args, HASH_ALGORITHM]).fetchone()[0]
        totals['current_metadata_fields'] = c.execute('SELECT count(*) FROM catalog_metadata' + clause + 'current=1', args).fetchone()[0]
        media = {r['status']: r['n'] for r in c.execute('SELECT status,count(*) n FROM catalog_media' + clause + 'current=1 GROUP BY status', args)}
        systems_rows = [dict(r) for r in c.execute('SELECT * FROM catalog_systems' + scope + ' ORDER BY system', args)]
        last = c.execute('SELECT * FROM catalog_runs ORDER BY id DESC LIMIT 1').fetchone()
        result = {'database': str(database), 'totals': dict(totals), 'media_links': media,
                  'systems': systems_rows, 'last_run': dict(last) if last else None,
                  'system_totals': {name: dict(counts) for name, counts in system_totals.items()}}
        result['unreferenced_media_files'] = c.execute('SELECT count(*) FROM catalog_files f' + clause.replace('system', 'f.system') + "f.status='present' AND f.kind IN ('image','video','manual','media') AND NOT EXISTS (SELECT 1 FROM catalog_media m WHERE m.asset_path=f.path AND m.current=1)", args).fetchone()[0]
        issue_scope = ' WHERE s.system IN (' + ','.join('?' for _ in systems) + ')' if systems else ''
        result['issues_by_kind'] = {r['kind']: r['n'] for r in c.execute(
            'SELECT i.kind,count(*) n FROM catalog_issues i JOIN catalog_systems s '
            'ON s.system=i.system AND s.last_run=i.run_id' + issue_scope + ' GROUP BY i.kind', args)}
        result['issue_scope'] = 'latest observation of each selected system'
        # Library-wide issues (for example unmapped folders) have no system.
        # Keep them separate and only show them for an unscoped report.
        observation = c.execute("SELECT id FROM catalog_runs WHERE mode IN ('scan','update') ORDER BY id DESC LIMIT 1").fetchone()
        result['library_issues_by_kind'] = {r['kind']: r['n'] for r in c.execute(
            'SELECT kind,count(*) n FROM catalog_issues WHERE system IS NULL AND run_id=? GROUP BY kind',
            (observation['id'],))} if not systems and observation else {}
    from core.catalog_reporting import render_catalog_report
    progress(render_catalog_report(result), flush=True)
    return result


def verify_catalog(config: dict, systems=None, *, rehash=False, progress=print) -> dict:
    """Hash observed payload components, reusing only current verified hashes."""
    from core.workflows import configured, definitions
    config = configured(config)
    database = Path(config['paths']['database'])
    if not database.is_file():
        raise ValueError('Run inventory scan before verification')
    root = Path(config['paths']['roms']).absolute()
    if systems:
        mappings, _ = definitions(config)
        unknown = set(systems) - mappings.keys()
        if unknown:
            raise ValueError('Unknown systems: ' + ', '.join(sorted(unknown)))
    safe_path(Path(root.anchor), root.relative_to(root.anchor).as_posix())
    if not root.is_dir():
        raise ValueError('Master root unavailable; verification not started')
    totals = Counter()
    with _catalog_lock(database), InventoryDatabase(database) as db:
        if not db.connection.execute("SELECT 1 FROM sqlite_master WHERE name='catalog_runs'").fetchone():
            raise ValueError('Run inventory scan before verification')
        _initialize(db, root)
        c = db.connection
        query = "SELECT * FROM catalog_files WHERE status='present' AND kind IN ('rom','rom_component')"
        args = systems or []
        if systems:
            query += ' AND system IN (' + ','.join('?' for _ in systems) + ')'
        rows = c.execute(query, args).fetchall()
        run = c.execute('INSERT INTO catalog_runs(mode,started_at,status,scope_json) VALUES(?,?,?,?)',
                        ('verify', now(), 'running', json.dumps(systems))).lastrowid
        c.commit()
        try:
            for number, row in enumerate(rows, 1):
                path = safe_path(root, row['path'])
                try:
                    fp, _ = fingerprint(path)
                    if fp != row['fingerprint']:
                        raise ValueError('Observation changed; run inventory update before hashing')
                    if not rehash and row['sha256'] and row['hash_fingerprint'] == fp and row['hash_algorithm'] == HASH_ALGORITHM:
                        totals['reused'] += 1
                        continue
                    progress(f"Hashing {number}/{len(rows)} {row['path']}", flush=True)
                    h = hashlib.sha256()
                    last = monotonic()
                    amount = 0
                    with path.open('rb') as handle:
                        while chunk := handle.read(4 * 1024 * 1024):
                            h.update(chunk)
                            amount += len(chunk)
                            if monotonic() - last >= 3:
                                progress(f"  {amount / 1048576:.0f} MiB read", flush=True)
                                last = monotonic()
                    if fingerprint(path)[0] != fp:
                        raise ValueError('File changed during hashing')
                    sha = h.hexdigest()
                    c.execute('UPDATE catalog_files SET sha256=?,hash_fingerprint=?,hash_algorithm=? WHERE path=?', (sha, fp, HASH_ALGORITHM, row['path']))
                    c.execute('INSERT INTO catalog_hashes(run_id,path,fingerprint,algorithm,sha256,verified_at) VALUES(?,?,?,?,?,?)', (run, row['path'], fp, HASH_ALGORITHM, sha, now()))
                    totals['hashed'] += 1
                except (OSError, ValueError) as exc:
                    totals['errors'] += 1
                    c.execute('UPDATE catalog_files SET hash_fingerprint=NULL WHERE path=?', (row['path'],))
                    c.execute('UPDATE catalog_games SET manifest_sha256=NULL WHERE system=? AND path IN (SELECT game_path FROM catalog_game_files WHERE file_path=?)', (row['system'], row['path']))
                    _issue(c, run, row['system'], row['path'], 'verification_failed', exc)
                    progress(f"ERROR {row['path']}: {exc}", flush=True)
                c.commit()
            # A manifest is complete only while all observed components have
            # current hashes. This is stored-file identity, not normalized ROM identity.
            for game in c.execute("SELECT * FROM catalog_games WHERE status='present' AND identity_status='ready'").fetchall():
                if systems and game['system'] not in systems:
                    continue
                parts = c.execute('SELECT f.* FROM catalog_files f JOIN catalog_game_files g ON g.file_path=f.path WHERE g.system=? AND g.game_path=? ORDER BY f.path', (game['system'], game['path'])).fetchall()
                if not parts or any(p['status'] != 'present' or not p['sha256'] or p['hash_fingerprint'] != p['fingerprint'] for p in parts):
                    continue
                base = Path(game['path']) if game['kind'] == 'directory' else Path(game['path']).parent
                manifest = [[os.path.relpath(p['path'], base), p['sha256']] for p in parts]
                sha = parts[0]['sha256'] if len(parts) == 1 and parts[0]['path'] == game['path'] else hashlib.sha256(json.dumps({'launcher': Path(game['path']).name if game['kind'] == 'file' else None, 'files': manifest}).encode()).hexdigest()
                c.execute('UPDATE catalog_games SET manifest_sha256=? WHERE system=? AND path=?', (sha, game['system'], game['path']))
            status = 'partial' if totals['errors'] else 'complete'
        except BaseException:
            c.rollback()
            c.execute('UPDATE catalog_runs SET status=?,finished_at=?,summary_json=? WHERE id=?', ('interrupted', now(), json.dumps(totals), run))
            c.commit()
            raise
        c.execute('UPDATE catalog_runs SET status=?,finished_at=?,summary_json=? WHERE id=?', (status, now(), json.dumps(totals), run))
        c.commit()
    progress('Hash verification: ' + ', '.join(f'{k}={v:,}' for k, v in totals.items()), flush=True)
    return dict(totals)
