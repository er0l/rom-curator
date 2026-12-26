"""Consolidate case-only media collisions while preserving every file and XML link."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import xml.etree.ElementTree as ET

from core.media import path_key, read_gamelist, safe_path
from core.metadata_compare import (METADATA_EXTENSIONS, PERSONAL_DIRECTORIES, MetadataFile,
                                  _destination, _hash, _root, _signature, _unchanged)


def _xml_signature(root: Path):
    path = safe_path(root, 'gamelist.xml')
    if not path.exists():
        return None
    observed = path.lstat()
    if not stat.S_ISREG(observed.st_mode):
        raise ValueError('Gamelist must be a regular non-symlink file')
    return _signature(observed)


def plan_consolidation(root: Path) -> dict:
    root = _root(root)
    xml_signature = _xml_signature(root)
    references = Counter()
    if xml_signature is not None:
        # Include custom fields and attributes, not just standard media tags.
        try:
            xml = read_gamelist(root / 'gamelist.xml')
        except ET.ParseError as error:
            raise ValueError(f'Cannot read gamelist references; XML was preserved: {error}') from error
        for element in xml.iter():
            for value in [element.text, *element.attrib.values()]:
                if value and value.strip():
                    references[path_key(value.strip(), root)] += 1
    if _xml_signature(root) != xml_signature:
        raise ValueError('Gamelist changed while reading references')
    groups = defaultdict(list)
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                if entry.name.startswith('.'):
                    continue
                path = Path(entry.path)
                if entry.is_symlink():
                    raise ValueError(f'Symlink paths are not managed: {path}')
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.casefold() in PERSONAL_DIRECTORIES:
                        continue
                    pending.append(path)
                relative = path.relative_to(root).as_posix()
                groups[relative.casefold()].append(relative)
    collisions = {key: sorted(values) for key, values in groups.items() if len(values) > 1}
    occupied = set(groups)
    report = {'root': str(root), 'status': 'preview', 'groups': [], 'moves': [],
              'xml_signature': list(xml_signature) if xml_signature is not None else None}
    for key, paths in sorted(collisions.items()):
        referenced = [p for p in paths if references[p]]
        reason = None
        if any(not (root / p).is_file() or Path(p).suffix.casefold() not in METADATA_EXTENSIONS for p in paths):
            reason = 'Directory or non-media collision requires separate review'
        elif any(parent.as_posix().casefold() in collisions for p in paths for parent in Path(p).parents if str(parent) != '.'):
            reason = 'Parent directory has a casing collision'
        elif len(referenced) > 1:
            reason = 'Multiple variants are referenced in gamelist.xml; no XML links will be rewritten'
        if reason:
            report['groups'].append({'paths': paths, 'action': 'blocked', 'reason': reason})
            continue
        keeper = referenced[0] if referenced else paths[0]
        report['groups'].append({'paths': paths, 'action': 'consolidate', 'keep': keeper})
        for relative in paths:
            if relative == keeper:
                continue
            original = Path(relative)
            number = 1
            while True:
                destination = original.with_name(f'{original.stem}-case-alt-{number}{original.suffix}').as_posix()
                if destination.casefold() not in occupied:
                    break
                number += 1
            occupied.add(destination.casefold())
            observed = (root / relative).lstat()
            report['moves'].append({'source': relative, 'target': destination,
                                    'bytes': observed.st_size, 'signature': list(_signature(observed))})
    report['blocked'] = sum(g['action'] == 'blocked' for g in report['groups'])
    return report


def _save_new(path: Path, report: dict) -> None:
    with open(path, 'x', opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
        json.dump(report, handle, indent=2)
        handle.write('\n')


def _verify_link(destination: Path, item: MetadataFile) -> None:
    # Read through one open handle: freshly published paths on CIFS may report
    # cached timestamps that disagree with fstat, despite unchanged contents.
    descriptor = os.open(destination, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size != item.size:
            raise ValueError('Published alternative has an unexpected type or size')
        checksum = hashlib.file_digest(handle, 'sha256').hexdigest()
        if _signature(os.fstat(handle.fileno())) != _signature(before) or checksum != item.sha256:
            raise ValueError('Published alternative failed read-back verification')
        current = destination.lstat()
        if (current.st_dev, current.st_ino) != (before.st_dev, before.st_ino):
            raise ValueError('Published alternative was replaced during verification')


def run_consolidation(root: Path, *, execute: bool = False, report_path: Path | None = None) -> dict:
    root = _root(root)
    if report_path:
        report_path = report_path.expanduser().absolute()
        safe_path(Path(report_path.anchor), report_path.relative_to(report_path.anchor).as_posix())
        if report_path.exists() or not report_path.parent.is_dir() or report_path.is_relative_to(root):
            raise ValueError('Report must be a new file outside the system folder, in an existing directory')
    report = plan_consolidation(root)
    print(f"Media case consolidation: {'EXECUTE' if execute else 'PREVIEW'}; "
          f"{len(report['groups'])} collision groups; {len(report['moves'])} alternative files to rename; "
          f"{report['blocked']} blocked", flush=True)
    for row in report['moves']:
        print(f"  RENAME {row['source']} -> {row['target']}", flush=True)
    for group in report['groups']:
        if group['action'] == 'blocked':
            print(f"  BLOCKED {group['paths']}: {group['reason']}", flush=True)
    print('All media contents and existing gamelist links are preserved.', flush=True)
    if not execute or not report['moves']:
        if report_path:
            _save_new(report_path, report)
            print(f'Report: {report_path}')
        return report

    expected_xml = tuple(report['xml_signature']) if report['xml_signature'] is not None else None
    for row in report['moves']:
        _unchanged(root, MetadataFile(row['source'], row['bytes'], tuple(row['signature'])))
    if _xml_signature(root) != expected_xml:
        raise ValueError('Gamelist changed before consolidation')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    journal = safe_path(root, f'.curator-backups/media-case-{stamp}.json')
    journal.parent.mkdir(parents=True, exist_ok=True)
    report.update(status='applying', journal=str(journal))
    _save_new(journal, report)

    def update():
        descriptor, temporary = tempfile.mkstemp(prefix='.media-case-', dir=journal.parent)
        try:
            with os.fdopen(descriptor, 'w') as handle:
                json.dump(report, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, journal)
        finally:
            Path(temporary).unlink(missing_ok=True)

    try:
        for row in report['moves']:
            if _xml_signature(root) != expected_xml:
                raise ValueError('Gamelist changed during consolidation')
            item = _hash(root, MetadataFile(row['source'], row['bytes'], tuple(row['signature'])))
            source = _unchanged(root, item)
            destination = _destination(root, row['target'])
            # Publish without overwrite. Hard linking preserves original bytes,
            # and read-back verification precedes removal of the original name.
            os.link(source, destination, follow_symlinks=False)
            row.update(status='published', sha256=item.sha256)
            update()
            _verify_link(destination, item)
            current = source.lstat()
            if _signature(current)[:-1] != item.signature[:-1]:
                raise ValueError(f'Alternative changed during rename: {source}')
            if _xml_signature(root) != expected_xml:
                raise ValueError('Gamelist changed before removing the old media name')
            source.unlink()
            row['status'] = 'renamed'
            update()
            print(f"  RENAMED {row['target']}", flush=True)
        report['status'] = 'complete'
    except Exception as error:
        report.update(status='partial', error=str(error))
        update()
        if report_path:
            _save_new(report_path, report)
        raise
    update()
    if report_path:
        _save_new(report_path, report)
        print(f'Report: {report_path}')
    print(f'Journal: {journal}', flush=True)
    return report
