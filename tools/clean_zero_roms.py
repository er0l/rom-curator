"""Recycle verified all-zero GBA payloads without touching metadata or media."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import zipfile

from core.device_reconcile import digest, rom_digest
from core.media import safe_path
from core.payload_cache import PayloadHashCache
from core.rom_import import CARTRIDGE_SCHEMA, SCHEMA, checked, fingerprint, observe, payload_size, save_new, zero_digest


def verify_zero(path: Path) -> list[int]:
    """Freshly verify a nonempty supported payload and stable file identity."""
    if path.suffix.lower() not in ('.gba', '.zip'):
        raise ValueError(f'Unsupported GBA ROM: {path}')
    before = fingerprint(path)
    if path.suffix.lower() == '.zip':
        with zipfile.ZipFile(path) as archive:
            if len([m for m in archive.infolist() if not m.is_dir()]) != 1:
                raise ValueError(f'Refusing ZIP with additional files: {path}')
    size = payload_size(path)
    if rom_digest(path) != zero_digest(size):
        raise ValueError(f'Payload is no longer entirely zero-filled: {path}')
    if fingerprint(path) != before:
        raise ValueError(f'ROM changed while checking: {path}')
    return before


def run_clean_zero(root: Path, recycle: Path, *, system: str,
                   from_report: Path | None = None, execute: bool = False) -> dict:
    """Scan GBA or recheck zero candidates from an existing GBA import audit."""
    if system != 'gba':
        raise ValueError('Zero-filled cleanup currently supports --systems gba only')
    library = checked(root)
    folder = safe_path(library, system)
    if not folder.is_dir():
        raise ValueError(f'System folder does not exist: {folder}')
    recycle = checked(recycle)
    if recycle == library or library in recycle.parents or recycle in library.parents:
        raise ValueError('Recycle bin must be separate from the ROM library')
    if from_report:
        plan = json.loads(from_report.read_text())
        if (not isinstance(plan, dict) or plan.get('schema') not in (SCHEMA, CARTRIDGE_SCHEMA) or
                plan.get('system') != system or plan.get('target') != str(folder) or
                not isinstance(plan.get('master'), list)):
            raise ValueError('Provide a GBA import audit for this exact master system folder')
        rows = plan['master']
    else:
        # Fresh reads are essential when deciding whether a ROM can be removed.
        with PayloadHashCache(None) as cache:
            rows = observe(folder, cache)
    selected = []
    missing = []
    for row in rows:
        if row.get('status') != 'zero_filled':
            continue
        path = safe_path(folder, row['path'])
        if not path.exists():
            missing.append(row['path'])
            continue
        selected.append({'path': row['path'], 'fingerprint': verify_zero(path)})
    if len({r['path'] for r in selected}) != len(selected):
        raise ValueError('Audit contains repeated candidate paths')
    print(f"Zero-filled cleanup: {'EXECUTE' if execute else 'PREVIEW'}; "
          f'{len(selected)} verified GBA ROM(s); {len(missing)} already absent', flush=True)
    for row in selected:
        print(f"  ZERO: {row['path']}", flush=True)
    record = {'system': system, 'root': str(folder), 'operations': selected,
              'already_absent': missing, 'status': 'preview'}
    if not execute or not selected:
        return record
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    destination_root = safe_path(recycle, f'zero-filled-{stamp}')
    destination_root.mkdir(parents=True, exist_ok=False)
    journal = destination_root / 'result.json'
    record['status'] = 'applying'
    save_new(journal, record)

    def update():
        temporary = destination_root / '.result.tmp'
        save_new(temporary, record)
        os.replace(temporary, journal)

    try:
        for row in selected:
            source = safe_path(folder, row['path'])
            if verify_zero(source) != row['fingerprint']:
                raise ValueError(f'ROM changed since preview: {source}')
            destination = safe_path(destination_root, f"{system}/{row['path']}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            checksum = digest(source)
            with source.open('rb') as incoming, destination.open('xb') as output:
                shutil.copyfileobj(incoming, output)
                output.flush()
                os.fsync(output.fileno())
            if digest(destination) != checksum or fingerprint(source) != row['fingerprint']:
                raise ValueError(f'Recycle copy verification failed: {source}')
            row.update(recycled_to=str(destination), status='backed_up')
            update()
            source.unlink()
            row['status'] = 'recycled'
            update()
            print(f"  RECYCLED: {row['path']}", flush=True)
        record['status'] = 'complete'
    except Exception as error:
        record.update(status='partial', error=str(error))
        update()
        raise
    update()
    print(f'Recycle journal: {journal}', flush=True)
    return record
