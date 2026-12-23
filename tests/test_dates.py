"""Release timestamp normalization, XML guards, and conservative recovery."""

from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, Mock
import xml.etree.ElementTree as ET

from core.dates import gamelist_year, release_year
from core.romm_media import result_from_record
from core.romm_sync import _to_year
from tools.gen_gamelist import _releasedate_str
from tools.repair_release_dates import candidates
from tools.repair_release_dates import main as repair_main


class ReleaseDateTests(unittest.TestCase):
    def test_recovery_fetches_correct_date_and_preserves_other_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            backup, current, database = root / 'before.xml', root / 'gamelist.xml', root / 'inventory.sqlite'
            backup.write_text('<gameList><game><path>./a.zip</path></game></gameList>')
            current.write_text('<gameList><game><path>./a.zip</path><releasedate>261780101T000000</releasedate><rating>0.8</rating><image>./images/a.png</image></game></gameList>')
            connection = sqlite3.connect(database)
            connection.execute('CREATE TABLE romm_roms (romm_id INTEGER, canonical_system TEXT, platform_slug TEXT, fs_name TEXT)')
            connection.execute("INSERT INTO romm_roms VALUES (1, 'snes', 'snes', 'a.zip')")
            connection.commit()
            connection.close()
            provider = Mock()
            provider.get_json.return_value = {'id': 1, 'fs_name': 'a.zip', 'metadatum': {'first_release_date': 763862400000}}
            arguments = ['repair', '--backup', str(backup), '--gamelist', str(current), '--system', 'snes', '--execute']
            with patch('sys.argv', arguments), patch('tools.repair_release_dates.load_config', return_value={'paths': {'database': str(database)}}), patch('tools.repair_release_dates.RommMedia.from_config', return_value=provider):
                repair_main()
            game = ET.parse(current).find('game')
            self.assertEqual(game.findtext('releasedate'), '19940101T000000')
            self.assertEqual(game.findtext('rating'), '0.8')
            self.assertEqual(game.findtext('image'), './images/a.png')
            saved = list((root / '.curator-backups').glob('*.xml'))
            self.assertEqual(len(saved), 1)
            self.assertEqual(ET.parse(saved[0]).findtext('game/releasedate'), '261780101T000000')

    def test_supported_provider_formats(self):
        for value in (1994, '1994', 763862400, 763862400000, '763862400', '763862400000',
                      '1994-03-17', '1994-03-17T00:00:00Z', '19940317', '19940317T000000'):
            with self.subTest(value=value):
                self.assertEqual(_to_year(value), 1994)

    def test_invalid_provider_dates(self):
        for value in (None, '', True, 'nonsense', '1994-02-30', '261780101T000000',
                      float('inf'), float('nan'), 1e30):
            with self.subTest(value=value):
                self.assertIsNone(release_year(value))

    def test_cache_year_guards_on_both_xml_paths(self):
        for value in (26178, '26178', 'invalid', 1994.5, None):
            with self.subTest(value=value):
                self.assertIsNone(_releasedate_str(value))
                self.assertNotIn('releasedate', result_from_record({'romm_id': 1, 'year': value}).metadata)
        self.assertEqual(gamelist_year(1994), '19940101T000000')

    def test_repair_only_dates_introduced_since_backup(self):
        before = ET.fromstring('<gameList><game><path>./a.zip</path></game><game><path>./b.zip</path><releasedate>261780101T000000</releasedate></game><game><path>./c.zip</path></game></gameList>')
        after = ET.fromstring('<gameList><game><path>./a.zip</path><releasedate>261780101T000000</releasedate><rating>0.8</rating></game><game><path>./b.zip</path><releasedate>261780101T000000</releasedate></game><game><path>./c.zip</path><releasedate>19940101T000000</releasedate></game><game><path>./d.zip</path><releasedate>261780101T000000</releasedate></game></gameList>')
        found = candidates(before, after, Path('/roms'))
        self.assertEqual([key for key, _ in found], ['a.zip'])
        self.assertEqual(found[0][1].findtext('rating'), '0.8')
