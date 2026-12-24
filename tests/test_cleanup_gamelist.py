"""Verify lossless duplicate cleanup and reviewed conflict decisions."""
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
from tools.cleanup_gamelist import plan_cleanup, run_cleanup


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'gamelist.xml'

    def write(self, text):
        self.path.write_text('<gameList>' + text + '</gameList>')

    def test_complementary_preview_and_idempotent_apply(self):
        self.write('<folder><name>Folder</name></folder><!--keep-->'
                   '<game id="a"><path>./a.zip</path><name>A</name><custom x="y"><v>z</v></custom></game>'
                   '<game><path>a.zip</path><desc>Description</desc><favorite>true</favorite></game>')
        before = self.path.read_bytes()
        report = run_cleanup(self.path)
        self.assertEqual(report['removed'], 1)
        self.assertEqual(self.path.read_bytes(), before)
        run_cleanup(self.path, execute=True)
        root = ET.parse(self.path).getroot()
        self.assertEqual(len(root.findall('game')), 1)
        self.assertEqual(root.findtext('game/custom/v'), 'z')
        self.assertEqual(root.findtext('game/desc'), 'Description')
        self.assertEqual(root.findtext('game/favorite'), 'true')
        self.assertIsNotNone(root.find('folder'))
        self.assertIn(b'<!--keep-->', self.path.read_bytes())
        self.assertEqual(len(list(self.path.parent.glob('.curator-backups/*'))), 1)
        self.assertEqual(run_cleanup(self.path, execute=True)['removed'], 0)

    def test_conflict_preserved_until_explicit_resolution(self):
        self.write('<game><path>a</path><rating>0.7</rating></game>'
                   '<game><path>a</path><rating>0.8</rating><desc>new</desc></game>')
        original, root, report = plan_cleanup(self.path)
        self.assertEqual(len(root.findall('game')), 2)
        conflict = report['groups'][0]['conflicts'][0]
        _, root, report = plan_cleanup(self.path, {conflict['id']: 1})
        self.assertEqual(root.findtext('game/rating'), '0.8')
        self.assertEqual(root.findtext('game/desc'), 'new')
        self.assertEqual(report['removed'], 1)
        with self.assertRaises(ValueError):
            plan_cleanup(self.path, {conflict['id']: 2})
        with self.assertRaises(ValueError):
            plan_cleanup(self.path, {'stale': 0})

    def test_attributes_nested_and_path_attributes_need_review(self):
        self.write('<game id="a"><path x="1">a</path><custom><x>1</x></custom></game>'
                   '<game id="b"><path x="2">./a</path><custom><x>2</x></custom></game>')
        _, root, report = plan_cleanup(self.path)
        self.assertEqual(len(root.findall('game')), 2)
        self.assertEqual(len(report['groups'][0]['conflicts']), 3)

    def test_multiway_and_duplicate_children_preserved(self):
        self.write('<game><path>a</path><custom>one</custom><custom>two</custom></game>'
                   '<game><path>a</path><desc>D</desc></game><game><path>a</path><name>A</name></game>')
        _, root, report = plan_cleanup(self.path)
        self.assertEqual(report['removed'], 2)
        self.assertEqual([x.text for x in root.find('game').findall('custom')], ['one', 'two'])

    def test_game_text_conflict_is_not_discarded(self):
        self.write('<game>first<path>a</path></game><game>second<path>a</path></game>')
        _, root, report = plan_cleanup(self.path)
        self.assertEqual(len(root.findall('game')), 2)
        conflict = report['groups'][0]['conflicts'][0]
        self.assertEqual(conflict['field'], 'text:#text')
        _, root, _ = plan_cleanup(self.path, {conflict['id']: 1})
        self.assertEqual(root.find('game').text, 'second')

    def test_review_guards_and_original_values(self):
        self.write('<game><path>a</path><name>A</name></game><game><path>a</path><name>B</name></game>')
        report = self.path.parent / 'review.json'
        run_cleanup(self.path, review=report)
        self.assertEqual(len(json.loads(report.read_text())['groups'][0]['original_entries']), 2)
        with self.assertRaises(ValueError):
            run_cleanup(self.path, review=report, execute=True)
        with self.assertRaises(ValueError):
            run_cleanup(self.path, review=self.path, execute=True)

    def test_first_policy_fills_missing_and_retains_original_values(self):
        self.write('<game><path>a</path><name>First</name><desc /></game>'
                   '<game><path>a</path><name>Second</name><desc>Filled</desc></game>')
        before = self.path.read_bytes()
        _, root, report = plan_cleanup(self.path, conflicts='first')
        self.assertEqual(report['removed'], 1)
        self.assertEqual(root.findtext('game/name'), 'First')
        self.assertEqual(root.findtext('game/desc'), 'Filled')
        self.assertEqual(report['groups'][0]['conflicts'][0]['resolution'], 'first')
        self.assertIn('Second', report['groups'][0]['original_entries'][1])
        self.assertEqual(self.path.read_bytes(), before)

    def test_last_policy_uses_last_entry_even_if_value_repeated(self):
        self.write('<game><path>a</path><name>A</name><desc>Keep</desc></game>'
                   '<game><path>a</path><name>B</name></game>'
                   '<game><path>a</path><name>A</name></game>')
        _, root, report = plan_cleanup(self.path, conflicts='last')
        self.assertEqual(root.findtext('game/name'), 'A')
        self.assertEqual(root.findtext('game/desc'), 'Keep')
        self.assertEqual(report['removed'], 2)

    def test_explicit_resolution_overrides_policy_and_stale_ids_rejected(self):
        self.write('<game><path>a</path><name>A</name></game>'
                   '<game><path>a</path><name>B</name></game>')
        _, _, report = plan_cleanup(self.path)
        ident = report['groups'][0]['conflicts'][0]['id']
        _, root, report = plan_cleanup(self.path, {ident: 1}, conflicts='first')
        self.assertEqual(root.findtext('game/name'), 'B')
        self.assertEqual(report['groups'][0]['conflicts'][0]['resolution'], 'explicit')
        with self.assertRaises(ValueError):
            plan_cleanup(self.path, {'stale': 0}, conflicts='first')

    def test_policy_execution_backs_up_and_is_idempotent(self):
        self.write('<game><path>a</path><name>A</name></game>'
                   '<game><path>a</path><name>B</name></game>')
        report_path = self.path.parent / 'automatic.json'
        report = run_cleanup(self.path, conflicts='first', review=report_path, execute=True)
        self.assertEqual(report['removed'], 1)
        self.assertEqual(len(ET.parse(self.path).getroot().findall('game')), 1)
        self.assertEqual(len(list(self.path.parent.glob('.curator-backups/*'))), 1)
        self.assertEqual(json.loads(report_path.read_text())['conflict_policy'], 'first')
        self.assertEqual(run_cleanup(self.path, conflicts='first', execute=True)['removed'], 0)
        with self.assertRaises(ValueError):
            plan_cleanup(self.path, conflicts='unknown')


if __name__ == '__main__':
    unittest.main()
