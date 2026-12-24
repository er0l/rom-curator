"""Exercise collection migration on disposable files, including interrupted retries."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from core.gamelist import write_gamelist
from tools.migrate_gamelist import migrate


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / 'arcade'
        self.dest = Path(self.temp.name) / 'mame2003-plus'
        self.source.mkdir()
        self.dest.mkdir()
        (self.dest / 'a.zip').write_bytes(b'rom')
        (self.source / 'images').mkdir()
        (self.source / 'images/a.png').write_bytes(b'image')
        self.xml = self.source / 'gamelist.xml'
        self.game = ('<game id="keep"><path>./mame2003-plus/a.zip</path>'
                     '<desc>Useful</desc><image>./images/a.png</image>'
                     '<custom attr="x"><nested>yes</nested></custom></game>')
        self.write(self.game)

    def write(self, games):
        self.xml.write_text('<gameList><!--keep--><game><path>other.zip</path></game>'
                            + games + '</gameList>')

    def run_migration(self, **kwargs):
        return migrate(self.source, self.dest, 'mame2003-plus', **kwargs)

    def test_preview_then_apply_and_repeat(self):
        before = self.xml.read_bytes()
        report = self.run_migration()
        self.assertEqual(report['entries'], ['a.zip'])
        self.assertEqual(self.xml.read_bytes(), before)
        self.assertFalse((self.dest / 'gamelist.xml').exists())
        self.run_migration(execute=True)
        root = ET.parse(self.dest / 'gamelist.xml').getroot()
        self.assertEqual(root.findtext('game/custom/nested'), 'yes')
        self.assertEqual(root.find('game').get('id'), 'keep')
        self.assertEqual(root.findtext('game/path'), './a.zip')
        self.assertEqual((self.dest / 'images/a.png').read_bytes(), b'image')
        self.assertTrue((self.source / 'images/a.png').exists())
        self.assertIn(b'<!--keep-->', self.xml.read_bytes())
        self.assertEqual(len(list((self.source / '.curator-backups').glob('*.xml'))), 1)
        self.assertEqual(self.run_migration(execute=True)['entries'], [])

    def test_collision_and_missing_rom_leave_source_entry(self):
        (self.dest / 'images').mkdir()
        (self.dest / 'images/a.png').write_bytes(b'different')
        before = self.xml.read_bytes()
        report = self.run_migration(execute=True)
        self.assertEqual(len(report['blocked']), 1)
        self.assertEqual(self.xml.read_bytes(), before)
        (self.dest / 'a.zip').unlink()
        self.assertIn('ROM is missing', self.run_migration()['blocked'][0]['reason'])

    def test_missing_media_reported_duplicates_preserved(self):
        (self.source / 'images/a.png').unlink()
        self.write(self.game * 2)
        report = self.run_migration(execute=True)
        self.assertEqual(len(report['missing_media']), 2)
        self.assertEqual(report['duplicate_paths'], {'a.zip': 2})
        self.assertEqual(len(ET.parse(self.dest / 'gamelist.xml').getroot().findall('game')), 2)

    def test_failure_after_destination_write_can_retry(self):
        def fail_source(path, *args, **kwargs):
            if path == self.xml:
                raise OSError('simulated failure')
            return write_gamelist(path, *args, **kwargs)
        with patch('tools.migrate_gamelist.write_gamelist', side_effect=fail_source):
            with self.assertRaises(OSError):
                self.run_migration(execute=True)
        self.assertEqual(len(ET.parse(self.xml).getroot().findall('game')), 2)
        self.run_migration(execute=True)
        self.assertEqual(len(ET.parse(self.dest / 'gamelist.xml').getroot().findall('game')), 1)
        self.assertEqual(len(ET.parse(self.xml).getroot().findall('game')), 1)

    def test_different_destination_metadata_is_not_overwritten(self):
        (self.dest / 'gamelist.xml').write_text(
            '<gameList><game><path>a.zip</path><desc>Different</desc></game></gameList>')
        self.assertEqual(len(self.run_migration(execute=True)['blocked']), 1)

    def test_symlink_media_and_escape_are_blocked(self):
        (self.source / 'images/a.png').unlink()
        (self.source / 'images/a.png').symlink_to(self.dest / 'a.zip')
        self.assertEqual(len(self.run_migration()['blocked']), 1)
        self.write(self.game.replace('./images/a.png', '../outside.png'))
        self.assertEqual(len(self.run_migration()['blocked']), 1)

    def test_report_must_be_new_and_destinations_separate(self):
        report = Path(self.temp.name) / 'report.json'
        report.write_text('{}')
        with self.assertRaises(ValueError):
            self.run_migration(report_path=report)
        with self.assertRaises(ValueError):
            migrate(self.source, self.source, 'mame2003-plus')
