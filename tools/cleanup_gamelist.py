"""Preview and consolidate duplicate XML game entries without touching ROMs."""

from collections import defaultdict
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET

from core.gamelist import write_gamelist
from core.media import path_key, read_gamelist


def _signature(element: ET.Element) -> tuple:
    return ("#comment" if element.tag is ET.Comment else str(element.tag), tuple(sorted(element.attrib.items())),
            (element.text or '').strip(), tuple(_signature(c) for c in element))


def plan_cleanup(path: Path, decisions: dict | None = None, *,
                 conflicts: str = 'review') -> tuple[ET.Element, ET.Element, dict]:
    """Merge complementary data; leave an entire group intact if unresolved."""
    if conflicts not in ('review', 'first', 'last'):
        raise ValueError('Conflict policy must be review, first, or last')
    original = read_gamelist(path)
    root = deepcopy(original)
    decisions = decisions or {}
    groups = defaultdict(list)
    for game in root.findall('game'):
        value = (game.findtext('path') or '').strip()
        if value:
            groups[path_key(value, path.parent)].append(game)
    report = {'gamelist': str(path.absolute()), 'groups': [], 'removed': 0,
              'conflict_policy': conflicts}
    known = set()
    for key, games in groups.items():
        if len(games) < 2:
            continue
        merged = deepcopy(games[0])
        group_conflicts = []
        # Attributes and all children (including custom/nested elements) matter.
        slots = [('text', '#text')] + [('attribute', k) for k in dict.fromkeys(k for g in games for k in g.attrib)]
        slots += [('element', k) for k in dict.fromkeys(c.tag for g in games for c in g)]
        for kind, tag in slots:
            variants = []
            signatures = []
            last_choice = 0
            for game in games:
                if kind == 'element':
                    value = [deepcopy(c) for c in game if c.tag == tag]
                else:
                    value = game.text if kind == 'text' else game.attrib.get(tag)
                if kind != 'element':
                    signature = (value.strip() or None) if value else None
                else:
                    if tag == 'path':
                        for child in value:
                            child.text = games[0].findtext('path')
                    # Treat a plain empty scalar as missing; preserve structured XML.
                    value = [c for c in value if len(c) or c.attrib or (c.text or '').strip() or not isinstance(c.tag, str)]
                    signature = tuple(_signature(c) for c in value) if value else None
                if signature is not None and signature not in signatures:
                    signatures.append(signature)
                    variants.append(value)
                if signature is not None:
                    last_choice = signatures.index(signature)
            if not variants:
                continue
            choice = 0
            if len(variants) > 1:
                ident = hashlib.sha256(repr((key, kind, '#comment' if tag is ET.Comment else str(tag), signatures)).encode()).hexdigest()
                known.add(ident)
                choice = decisions.get(ident)
                resolution = 'explicit' if choice is not None else None
                if choice is None and conflicts != 'review':
                    choice = 0 if conflicts == 'first' else last_choice
                    resolution = conflicts
                if choice is not None and (type(choice) is not int or not 0 <= choice < len(variants)):
                    raise ValueError(f'Invalid resolution for {ident}')
                group_conflicts.append({'id': ident, 'field': f"{kind}:{'#comment' if tag is ET.Comment else tag}",
                                  'values': variants if kind != 'element' else
                                  [[ET.tostring(c, encoding='unicode') for c in v] for v in variants],
                                  'choice': choice, 'resolution': resolution})
            if choice is None:
                continue
            if kind == 'text':
                merged.text = variants[choice]
            elif kind == 'attribute':
                merged.set(tag, variants[choice])
            else:
                old = [c for c in merged if c.tag == tag]
                position = list(merged).index(old[0]) if old else len(merged)
                for c in old:
                    merged.remove(c)
                for offset, c in enumerate(variants[choice]):
                    merged.insert(position + offset, deepcopy(c))
        unresolved = any(c['choice'] is None for c in group_conflicts)
        item = {'path': key, 'entries': len(games), 'conflicts': group_conflicts,
                'action': 'review' if unresolved else 'merge',
                'original_entries': [ET.tostring(g, encoding='unicode') for g in games]}
        report['groups'].append(item)
        if not unresolved:
            position = list(root).index(games[0])
            for game in games:
                root.remove(game)
            root.insert(position, merged)
            report['removed'] += len(games) - 1
    unknown = set(decisions) - known
    if unknown:
        raise ValueError('Resolutions contain unknown/stale conflict IDs; regenerate the review')
    return original, root, report


def run_cleanup(path: Path, *, execute: bool = False, review: Path | None = None,
                resolutions: Path | None = None, conflicts: str = 'review') -> dict:
    if not path.is_file() or path.is_symlink():
        raise ValueError('Provide an existing regular, non-symlink gamelist.xml')
    if review and (review.absolute() == path.absolute() or review.exists()):
        raise ValueError('Review output must be a new file, separate from the gamelist')
    decisions = json.loads(resolutions.read_text()) if resolutions else {}
    if not isinstance(decisions, dict):
        raise ValueError('Resolutions must be a JSON object of conflict ID to value index')
    original, root, report = plan_cleanup(path, decisions, conflicts=conflicts)
    report['status'] = 'preview'
    # Publish review before XML so every original conflicting value is retained.
    if review:
        with open(review, 'x', opener=lambda p, flags: os.open(p, flags, 0o600)) as handle:
            json.dump(report, handle, indent=2)
            handle.write('\n')
    pending = sum(g['action'] == 'review' for g in report['groups'])
    if conflicts != 'review':
        print(f'Conflict policy: {conflicts} non-empty value per field; explicit resolutions override', flush=True)
    print(f"Gamelist cleanup: {'EXECUTE' if execute else 'PREVIEW'}; "
          f"{len(report['groups'])} duplicate groups; {report['removed']} redundant entries "
          f"{'to remove' if not execute else 'selected for removal'}; {pending} groups need review", flush=True)
    if execute:
        changed = write_gamelist(path, root, expected=original)
        print('XML saved with backup in .curator-backups' if changed else 'No XML changes')
    if review:
        print(f'Review: {review}')
    return report
