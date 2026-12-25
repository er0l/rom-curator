"""Cartridge import coverage beyond GBA and compatibility with saved GBA plans."""

from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from core.rom_import import CARTRIDGE_SCHEMA, SCHEMA, apply, audit
from romcurator import main


class CartridgeImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source, self.target = self.root / 'card/gbc', self.root / 'master/gbc'
        self.source.mkdir(parents=True)
        self.target.mkdir(parents=True)
        self.cache = self.root / 'cache.sqlite'
        self.recycle = self.root / 'recycle'
        self.result = self.root / 'result.json'
        self.quiet = lambda *a, **k: None

    def zipped(self, root, filename, member, data):
        path = root / filename
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(member, data)
        return path

    def audit(self, **kwargs):
        return audit(self.source, self.target, system='gbc', extensions={'.gbc', '.sgb'},
                     cache_path=self.cache, progress=self.quiet, **kwargs)

    def apply(self, plan, **kwargs):
        return apply(plan, recycle=self.recycle, result=self.result, cache_path=self.cache,
                     progress=self.quiet, **kwargs)

    def test_gbc_payload_identity_and_independent_additions(self):
        (self.source / 'renamed.gbc').write_bytes(b'existing game')
        self.zipped(self.target, 'NAS name.zip', 'inside.GBC', b'existing game')
        self.zipped(self.source, 'new.zip', 'new.sgb', b'new game')
        self.zipped(self.source, 'different.zip', 'd.gbc', b'card variant')
        self.zipped(self.target, 'different.zip', 'd.gbc', b'master variant')
        plan = self.audit()
        self.assertEqual(plan['schema'], CARTRIDGE_SCHEMA)
        self.assertEqual(plan['system'], 'gbc')
        self.assertEqual(plan['extensions'], ['.gbc', '.sgb'])
        self.assertEqual(plan['counts'], {'identical': 1, 'add_missing': 1, 'review_difference': 1})
        self.assertEqual(self.audit()['hash_cache']['hashed'], 0)
        result = self.apply(plan, add_missing=True)
        self.assertEqual(result['system'], 'gbc')
        self.assertEqual((self.target / 'new.zip').read_bytes(), (self.source / 'new.zip').read_bytes())
        self.assertNotEqual((self.target / 'different.zip').read_bytes(), (self.source / 'different.zip').read_bytes())
        self.assertFalse((self.target / 'renamed.gbc').exists())

    def test_recovery_preserves_master_representation_both_directions(self):
        (self.source / 'raw.gbc').write_bytes(b'working raw')
        old_zip = self.zipped(self.target, 'raw.zip', 'raw.gbc', bytes(100)).read_bytes()
        self.zipped(self.source, 'zipped.zip', 'zipped.gbc', b'working zip')
        (self.target / 'zipped.gbc').write_bytes(bytes(200))
        plan = self.audit()
        self.assertEqual(plan['counts'], {'recover_zero_filled': 2})
        result = self.apply(plan, recover_zero_filled=True)
        with zipfile.ZipFile(self.target / 'raw.zip') as archive:
            self.assertEqual(archive.read(archive.namelist()[0]), b'working raw')
        self.assertEqual((self.target / 'zipped.gbc').read_bytes(), b'working zip')
        backups = {Path(row['target']).name: Path(row['recycled_to']) for row in result['operations']}
        self.assertEqual(backups['raw.zip'].read_bytes(), old_zip)
        self.assertEqual(backups['zipped.gbc'].read_bytes(), bytes(200))
        self.assertTrue(all('/gbc/' in str(p) for p in backups.values()))

    def test_multiple_cartridge_systems_share_workflow(self):
        for system, extension in [('gb', 'gb'), ('gamegear', 'gg'), ('nes', 'nes'),
                                  ('snes', 'sfc'), ('megadrive', 'md'), ('n64', 'z64')]:
            with self.subTest(system=system):
                source, target = self.root / f'card/{system}', self.root / f'master/{system}'
                source.mkdir(); target.mkdir()
                (source / f'game.{extension}').write_bytes(b'cartridge')
                plan = audit(source, target, system=system, extensions={extension}, progress=self.quiet)
                result = apply(plan, recycle=self.recycle, result=self.root / f'{system}.json',
                               cache_path=self.cache, add_missing=True, progress=self.quiet)
                self.assertEqual(result['status'], 'complete')
                self.assertEqual((target / f'game.{extension}').read_bytes(), b'cartridge')

    def test_wrong_payload_extra_files_and_zero_source_stay_for_review(self):
        self.zipped(self.source, 'wrong.zip', 'game.gba', b'data')
        extra = self.zipped(self.source, 'extra.zip', 'game.gbc', b'data')
        with zipfile.ZipFile(extra, 'a') as archive:
            archive.writestr('second.gbc', b'other')
        (self.source / 'zero.gbc').write_bytes(bytes(100))
        (self.source / 'empty.gbc').touch()
        (self.source / 'unsupported.7z').write_bytes(b'not supported')
        (self.source / 'images').mkdir()
        (self.source / 'images/art.gbc').write_bytes(b'not a game')
        plan = self.audit()
        self.assertEqual(plan['counts'], {'review_source': 5})
        result = self.apply(plan, add_missing=True)
        self.assertEqual(result['operations'], [])
        self.assertEqual(list(self.target.iterdir()), [])

    def test_cache_does_not_bypass_extension_validation(self):
        self.zipped(self.source, 'game.zip', 'game.gbc', b'data')
        self.audit()
        other = audit(self.source, self.target, system='gamegear', extensions={'gg'},
                      cache_path=self.cache, progress=self.quiet)
        self.assertEqual(other['counts'], {'review_source': 1})
        self.assertEqual(other['hash_cache']['hits'], 0)

    def test_bounded_reads_and_stale_plan(self):
        rom = self.source / 'game.gbc'
        rom.write_bytes(b'game' * 20)
        with patch('core.cartridge_payload.MAX_PAYLOAD_BYTES', 64):
            self.assertEqual(self.audit()['counts'], {'review_source': 1})
        plan = self.audit()
        rom.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'stale or edited'):
            self.apply(plan, add_missing=True)
        self.assertFalse(self.result.exists())

    def test_legacy_gba_plan_still_applies(self):
        (self.source / 'game.gba').write_bytes(b'legacy')
        plan = audit(self.source, self.target, progress=self.quiet)
        self.assertEqual(plan['schema'], SCHEMA)
        self.assertNotIn('extensions', plan)
        self.apply(plan, add_missing=True)
        self.assertEqual((self.target / 'game.gba').read_bytes(), b'legacy')

    def test_generic_staging_failure_preserves_master_and_source(self):
        source = self.source / 'new.gbc'
        source.write_bytes(b'working game')
        plan = self.audit()
        with patch('core.rom_import.shutil.copyfile', side_effect=lambda src, dst: Path(dst).write_bytes(b'wrong')):
            with self.assertRaisesRegex(ValueError, 'verification failed'):
                self.apply(plan, add_missing=True)
        self.assertEqual(source.read_bytes(), b'working game')
        self.assertFalse((self.target / 'new.gbc').exists())

    def test_legacy_recovery_repackages_raw_gba_into_master_zip(self):
        (self.source / 'zero.gba').write_bytes(b'working GBA game')
        self.zipped(self.target, 'zero.zip', 'zero.gba', bytes(100))
        plan = audit(self.source, self.target, progress=self.quiet)
        self.apply(plan, recover_zero_filled=True)
        with zipfile.ZipFile(self.target / 'zero.zip') as archive:
            self.assertEqual(archive.read('zero.gba'), b'working GBA game')

    def test_generic_symlinks_and_edited_system_refused(self):
        (self.source / 'game.gbc').symlink_to(self.root / 'outside.gbc')
        self.assertEqual(self.audit()['counts'], {'review_source': 1})
        plan = self.audit()
        for system in ('../outside', 'gbc/escape'):
            edited = deepcopy(plan); edited['system'] = system
            with self.assertRaises(ValueError):
                self.apply(edited, add_missing=True)

    def test_cli_mapped_folders_and_mapping_change_guards(self):
        config = {'paths': {'roms': str(self.target.parent), 'payload_hash_cache': str(self.cache),
                            'recycle_bin': str(self.recycle)}}
        mappings = {'gbc': {'nas': 'gbc', 'extensions': ['gbc', 'sgb']},
                    'psx': {'nas': 'psx'}, 'dos': {'nas': 'dos', 'folder_based': True}}
        (self.source / 'game.gbc').write_bytes(b'new game')
        report = self.root / 'plan.json'
        with patch('romcurator.load_config', return_value=config), \
                patch('romcurator._load_configured_mappings', return_value=mappings), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(main(['import', 'roms', '--source', str(self.source.parent),
                                   '--systems', 'gbc', '--report', str(report)]), 0)
            self.assertEqual(main(['import', 'roms', '--plan', str(report)]), 0)
            mappings['gbc']['extensions'] = ['gbc']
            self.assertEqual(main(['import', 'roms', '--plan', str(report), '--add-missing', '--execute']), 1)
            for system in ('psx', 'dos', 'unknown', 'gbc,gb'):
                self.assertEqual(main(['import', 'roms', '--source', str(self.source.parent),
                                       '--systems', system, '--report', str(self.root / 'unused.json')]), 1)
        self.assertFalse((self.target / 'game.gbc').exists())

    def test_cli_uses_mapped_nas_alias(self):
        config = {'paths': {'roms': str(self.target.parent), 'payload_hash_cache': str(self.cache)}}
        (self.source / 'game.gbc').write_bytes(b'new game')
        report = self.root / 'alias.json'
        with patch('romcurator.load_config', return_value=config), \
                patch('romcurator._load_configured_mappings', return_value={'color': {'nas': 'gbc', 'extensions': ['gbc']}}), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(main(['import', 'roms', '--source', str(self.source.parent),
                                   '--systems', 'color', '--report', str(report)]), 0)
        plan = json.loads(report.read_text())
        self.assertEqual(plan['system'], 'color')
        self.assertEqual(plan['target'], str(self.target))
