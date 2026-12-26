"""Detection, duplicate verification and launcher-only execution fixtures."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from core.scummvm import launcher_games
from core.scummvm_consolidate import apply_plan, build_plan, save_plan, _detector
from core.workflows import enrich_gamelists


FAKE = '''#!/usr/bin/env python3
import sys
from pathlib import Path
args=sys.argv[1:]
if '--version' in args:
 print('ScummVM fixture 1.0')
 sys.exit(0)
folder=Path(next(x.split('=',1)[1] for x in args if x.startswith('--path=')))
if '--detect' in args:
 print('Creating configuration file: '+next(x.split('=',1)[1] for x in args if x.startswith('--config=')))
 if folder.name.startswith('unknown'):
  print('The game seems to be an unknown game variant.')
 if folder.name.startswith('empty'):
  print('No games found')
 else:
  print('scumm:monkey                   The Secret of Monkey Island (DOS/English) '+str(folder))
  if folder.name.startswith('ambiguous'):
   print('scumm:monkey2                  Monkey Island 2 '+str(folder))
elif '--add' in args:
 config=Path(next(x.split('=',1)[1] for x in args if x.startswith('--config=')))
 config.write_text('[monkey]\\nengineid=scumm\\ngameid=monkey\\ndescription=Monkey Island\\nlanguage=en\\nplatform=pc\\npath='+str(folder)+'\\n')
'''


class ConsolidationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'roms' / 'scummvm'
        self.root.mkdir(parents=True)
        self.recycle = self.base / 'recycle'
        self.recycle.mkdir()
        self.binary = self.base / 'detector'
        self.binary.write_text(FAKE)
        self.binary.chmod(0o755)

    def file(self, relative, data=b'fixture game data'):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def plan(self, **kwargs):
        return build_plan(self.root, binary=str(self.binary), progress=lambda _: None, **kwargs)

    def apply(self, plan):
        return apply_plan(plan, binary=str(self.binary), recycle=self.recycle, progress=lambda _: None)

    def fixture(self):
        self.file('monkey/data.000')
        self.file('monkey/monkey.scummvm', b'monkey\n')
        self.file('Monkey Island/data.000')
        self.file('monkey.svm', b'Monkey Island (DOS/English)\n')
        self.file('manuals/monkey-manual.pdf', b'%PDF-1.4\nfixture manual\n%%EOF\n')
        self.file('gamelist.xml', b'<gameList custom="yes"><!--keep--><game><path>./monkey.svm</path><name>User title</name><favorite>true</favorite><custom a="b">keep</custom><manual>./manuals/monkey-manual.pdf</manual></game></gameList>')

    def test_preview_hashes_duplicates_and_never_writes_library(self):
        self.fixture()
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        plan = self.plan()
        self.assertEqual(len(plan['duplicate_groups']), 1)
        self.assertEqual(plan['duplicate_groups'][0]['canonical'], 'monkey')
        self.assertEqual(len(plan['actions']), 1)
        self.assertEqual(plan['actions'][0]['contents'], 'scumm:monkey\n')
        self.assertEqual(plan['actions'][0]['retire'], ['monkey.svm'])
        self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        save_plan(self.base / 'plan.json', plan)
        with self.assertRaises(FileExistsError):
            save_plan(self.base / 'plan.json', plan)
        with self.assertRaises(ValueError):
            save_plan(self.root / 'plan.json', plan)

    def test_same_game_id_and_sizes_do_not_prove_same_bytes(self):
        self.file('first/data.bin', b'AAAA')
        self.file('second/data.bin', b'BBBB')
        plan = self.plan()
        self.assertEqual(plan['duplicate_groups'], [])
        self.assertEqual(len(plan['actions']), 2)

    def test_unknown_and_ambiguous_detection_and_case_collisions_are_review_only(self):
        for name in ['unknown', 'ambiguous', 'empty', 'Game', 'game']:
            self.file(name + '/data.bin')
        plan = self.plan()
        self.assertEqual(plan['actions'], [])
        self.assertTrue(all(r['status'] == 'review' for r in plan['folders']))
        self.assertEqual(self.plan(), plan)  # Temporary detector paths cannot make plans stale.

    def test_detector_never_changes_real_config_and_handles_real_table_format(self):
        folder = self.file('monkey/data.bin').parent
        real_config = self.base / 'user.ini'
        real_config.write_text('[scummvm]\nkeep=yes\n')
        self.assertEqual(_detector(str(self.binary), folder)['engineid'], 'scumm')
        self.assertEqual(real_config.read_text(), '[scummvm]\nkeep=yes\n')
        self.assertFalse((folder / 'scummvm.ini').exists())

    def test_timeout_is_stable_and_diagnostic_edits_cannot_change_actions(self):
        folder = self.file('unknown/data.bin').parent
        with patch('core.scummvm_consolidate.subprocess.run', side_effect=subprocess.TimeoutExpired(['fixture'], 120)):
            with self.assertRaisesRegex(ValueError, 'timed out after 120'):
                _detector(str(self.binary), folder)
        plan = self.plan()
        plan['folders'][0]['diagnostic'] = 'Review note without operational changes'
        self.apply(plan)
        self.assertFalse((self.root / '.curator-backups').exists())

    def test_execute_preserves_data_and_custom_xml_and_backs_up_retired_launchers(self):
        self.fixture()
        old_xml = (self.root / 'gamelist.xml').read_bytes()
        plan = self.plan()
        self.apply(plan)
        self.assertEqual((self.root / 'monkey/data.000').read_bytes(), b'fixture game data')
        self.assertTrue((self.root / 'Monkey Island/data.000').exists())
        self.assertFalse((self.root / 'monkey.svm').exists())
        self.assertEqual((self.root / 'monkey/monkey.scummvm').read_text(), 'scumm:monkey\n')
        xml = ET.parse(self.root / 'gamelist.xml').getroot()
        self.assertEqual(xml.findtext('game/path'), './monkey/monkey.scummvm')
        self.assertEqual(xml.findtext('game/favorite'), 'true')
        self.assertEqual(xml.findtext('game/name'), 'User title')
        self.assertEqual(xml.find('game/custom').attrib, {'a': 'b'})
        journal = next((self.root / '.curator-backups').glob('scummvm-*/result.json'))
        self.assertEqual(json.loads(journal.read_text())['status'], 'complete')
        self.assertEqual((journal.parent / 'monkey.svm').read_text(), 'Monkey Island (DOS/English)\n')
        self.assertEqual((journal.parent / 'gamelist.xml').read_bytes(), old_xml)
        recycled = json.loads(journal.read_text())['recycled']
        self.assertEqual(Path(recycled['monkey.svm']).read_text(), 'Monkey Island (DOS/English)\n')
        games = launcher_games(self.root)
        self.assertEqual(list(games), ['monkey/monkey.scummvm'])
        mappings = self.base / 'mappings'
        (mappings / 'layouts').mkdir(parents=True)
        (mappings / 'systems.yaml').write_text('scummvm:\n  nas: scummvm\n  folder_based: true\n')
        config = {'_config_dir': str(self.base), 'paths': {'roms': str(self.root.parent),
                  'database': str(self.base / 'index.sqlite'), 'mappings': str(mappings / 'systems.yaml')}}
        with redirect_stdout(io.StringIO()) as output:
            self.assertTrue(enrich_gamelists(config, ['scummvm'], offline=True, execute=True))
        self.assertIn('1 live games:', output.getvalue())
        self.assertEqual(ET.parse(self.root / 'gamelist.xml').findtext('game/manual'), './manuals/monkey-manual.pdf')

    def test_repeated_consolidation_is_idempotent_and_manifest_detects_changed_launcher(self):
        self.fixture()
        self.apply(self.plan())
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        self.apply(self.plan())
        self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        self.file('monkey/monkey.scummvm', b'changed:hook\n')
        with self.assertRaisesRegex(ValueError, 'changed'):
            launcher_games(self.root)

    def test_canonical_alias_and_casing_survive_subsequent_audits(self):
        self.file('monkey/data.bin')
        self.file('MonkeyAlias.svm', b'monkey\n')
        self.file('monkey/monkey.scummvm', b'monkey\n')
        plan = self.plan()
        self.assertEqual(plan['actions'][0]['launcher'], 'monkey/MonkeyAlias.scummvm')
        self.apply(plan)
        second = self.plan()
        self.assertEqual(second['actions'][0]['launcher'], 'monkey/MonkeyAlias.scummvm')
        self.assertEqual(second['actions'][0]['retire'], [])

    def test_qualified_legacy_hook_still_gets_the_libretro_extension(self):
        self.file('monkey/data.bin')
        self.file('monkey/monkey.svm', b'scumm:monkey\n')
        plan = self.plan()
        self.assertEqual(plan['actions'][0]['launcher'], 'monkey/monkey.scummvm')
        self.assertEqual(plan['actions'][0]['retire'], ['monkey/monkey.svm'])

    def test_data_changed_during_detection_prevents_a_plan(self):
        self.file('monkey/data.bin')
        def changed(binary, folder):
            self.file('monkey/data.bin', b'changed payload')
            return {'status': 'review', 'reason': 'fixture'}
        with patch('core.scummvm_consolidate._detector', side_effect=changed):
            with self.assertRaisesRegex(ValueError, 'changed during detection'):
                self.plan()

    def test_stale_or_edited_plan_refused_without_launcher_changes(self):
        self.fixture()
        plan = self.plan()
        plan['actions'][0]['contents'] = 'bad:bad\n'
        with self.assertRaisesRegex(ValueError, 'stale or edited'):
            self.apply(plan)
        self.assertTrue((self.root / 'monkey.svm').exists())
        plan = self.plan()
        self.file('monkey/data.000', b'changed game payload')
        with self.assertRaisesRegex(ValueError, 'stale or edited'):
            self.apply(plan)
        self.assertFalse((self.root / '.curator-backups').exists())

    def test_xml_conflicts_remain_for_review_unless_policy_explicit(self):
        self.fixture()
        self.file('gamelist.xml', b'<gameList><game><path>./monkey.svm</path><favorite>true</favorite></game><game><path>./monkey/monkey.scummvm</path><favorite>false</favorite></game></gameList>')
        self.assertEqual(self.plan()['actions'], [])
        plan = self.plan(conflicts='first')
        self.apply(plan)
        xml = ET.parse(self.root / 'gamelist.xml').getroot()
        self.assertEqual(len(xml.findall('game')), 1)
        self.assertEqual(xml.findtext('game/favorite'), 'true')

    def test_device_format_uses_device_path_and_quotes_folder_names(self):
        self.file("Monkey's Island/data.bin")
        with self.assertRaises(ValueError):
            self.plan(format='unofficialos')
        plan = self.plan(format='unofficialos', device_root='/storage/roms/scummvm')
        self.assertIn('/storage/roms/scummvm/Monkey', plan['actions'][0]['contents'])
        self.assertNotIn(str(self.root), plan['actions'][0]['contents'])
        self.apply(plan)
        game = next(iter(launcher_games(self.root).values()))
        self.assertTrue(game.launcher.relative_to(self.root).as_posix().startswith('launchers/'))

    def test_symlink_game_data_is_refused(self):
        self.file('monkey/data.bin')
        (self.root / 'monkey/link').symlink_to('/tmp')
        with self.assertRaisesRegex(ValueError, 'Symlink'):
            self.plan()

    def test_case_only_destination_conflicts_are_reviewed_before_execution(self):
        self.file('monkey/data.bin')
        self.file('monkey/MONKEY.scummvm', b'monkey\n')
        plan = self.plan()
        self.assertEqual(plan['actions'], [])
        self.assertIn('casing conflict', plan['folders'][0]['reason'])

    def test_failure_leaves_original_launchers_and_recoverable_journal(self):
        self.fixture()
        plan = self.plan()
        with patch('core.scummvm_consolidate.write_gamelist', side_effect=OSError('fixture failure')):
            with self.assertRaises(OSError):
                self.apply(plan)
        self.assertTrue((self.root / 'monkey.svm').exists())
        journal = next((self.root / '.curator-backups').glob('scummvm-*/result.json'))
        self.assertEqual(json.loads(journal.read_text())['status'], 'partial')
        self.assertTrue((journal.parent / 'monkey/monkey.scummvm').exists())

    def test_recycle_configuration_and_copy_failure_prevent_retirement(self):
        self.fixture()
        plan = self.plan()
        with self.assertRaisesRegex(ValueError, 'recycle bin'):
            apply_plan(plan, binary=str(self.binary), progress=lambda _: None)
        self.assertFalse((self.root / '.curator-backups').exists())
        with patch('core.scummvm_consolidate.recycle_retired', side_effect=OSError('Recycle copy failed')):
            with self.assertRaises(OSError):
                self.apply(plan)
        self.assertTrue((self.root / 'monkey.svm').exists())
        self.assertEqual((self.root / 'monkey/monkey.scummvm').read_text(), 'monkey\n')
        self.assertFalse((self.root / '.curator-scummvm.json').exists())
