"""ScummVM launcher selection and enrichment on disposable game folders."""

from contextlib import redirect_stdout
import io
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import yaml

from core.media_library import load_library
from core.scummvm import launcher_games
from core.workflows import enrich_gamelists


PDF = b'%PDF-1.4\nfixture manual\n%%EOF\n'
PNG = b'\x89PNG\r\n\x1a\n' + b'fixture image' * 4


class ScummvmTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'roms' / 'scummvm'
        self.root.mkdir(parents=True)
        mappings = self.base / 'mappings'
        (mappings / 'layouts').mkdir(parents=True)
        self.mapping = {'scummvm': {'nas': 'scummvm', 'folder_based': True, 'subfolder_exclude': True}}
        (mappings / 'systems.yaml').write_text(yaml.safe_dump(self.mapping))
        self.config = {'_config_dir': str(self.base), 'paths': {
            'roms': str(self.root.parent), 'database': str(self.base / 'inventory.sqlite'),
            'mappings': str(mappings / 'systems.yaml')}}

    def file(self, name, contents=b'game data'):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(contents)
        return p

    def test_contents_select_folder_and_display_name_instead_of_internal_files(self):
        self.file('queen.svm', b'Flight of the Amazon Queen\r\n')
        self.file('Flight of the Amazon Queen/queen.1')
        self.file('Flight of the Amazon Queen/nested.scummvm', b'queen')
        self.file('unreferenced/game.zip')
        games = launcher_games(self.root)
        self.assertEqual(list(games), ['queen.svm'])
        self.assertEqual(games['queen.svm'].title, 'Flight of the Amazon Queen')
        self.assertEqual(games['queen.svm'].folder, self.root / 'Flight of the Amazon Queen')

    def test_nested_content_reference_bom_and_legacy_engine_id(self):
        self.file('queen.svm', b'\xef\xbb\xbfgames/Queen\n')
        self.file('games/Queen/data.bin')
        self.file('Journey.scummvm', b'stark:tlj')
        self.file('Journey/data.bin')
        games = launcher_games(self.root)
        self.assertEqual(games['queen.svm'].folder, self.root / 'games/Queen')
        self.assertEqual(games['queen.svm'].title, 'Queen')
        self.assertEqual(games['Journey.scummvm'].title, 'Journey')

    def test_description_fallback_and_unresolved_launcher_remain_visible(self):
        self.file('queen.svm', b'Queen (DOS/English)\n')
        self.file('queen/data.bin')
        self.file('lost.svm', b'Unavailable Game\n')
        messages = []
        games = launcher_games(self.root, progress=messages.append)
        self.assertEqual(games['queen.svm'].folder, self.root / 'queen')
        self.assertEqual(games['queen.svm'].title, 'Queen (DOS/English)')
        self.assertIsNone(games['lost.svm'].folder)
        self.assertTrue(any('lost.svm' in m and 'unresolved' in m for m in messages))

    def test_empty_multiline_oversized_and_escaping_references_are_rejected(self):
        for data in [b'', b'one\ntwo', b'x' * 4097, b'../outside', b'/tmp/outside', b'..\\outside', b'\xff']:
            with self.subTest(data=data[:30]):
                self.file('bad.svm', data)
                with self.assertRaises(ValueError):
                    launcher_games(self.root)

    def test_launcher_or_referenced_directory_symlink_is_refused(self):
        outside = self.base / 'outside'
        outside.mkdir()
        path = self.file('queen.svm', b'linked')
        (self.root / 'linked').symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'Symlink'):
            launcher_games(self.root)
        (self.root / 'linked').unlink()
        path.unlink()
        path.symlink_to(self.file('text', b'queen'))
        with self.assertRaisesRegex(ValueError, 'Symlink'):
            launcher_games(self.root)

    def test_no_launchers_never_falls_back_to_all_data(self):
        self.file('Game/data.zip')
        with self.assertRaisesRegex(ValueError, 'No top-level'):
            launcher_games(self.root)

    def fixture(self):
        self.file('queen.svm', b'Flight of the Amazon Queen\n')
        self.file('Flight of the Amazon Queen/queen.1')
        self.file('Flight of the Amazon Queen/extra.zip')
        self.file('Flight of the Amazon Queen/queen.scummvm', b'queen')
        self.file('Flight of the Amazon Queen/credits.bmp')
        self.file('manuals/Flight of the Amazon Queen-manual.pdf', PDF)
        self.file('images/queen-image.png', PNG)
        self.file('gamelist.xml', b'<gameList custom="yes"><!--keep--><folder><path>./Extras</path></folder><game><path>./queen.svm</path><name>User name</name><favorite>true</favorite></game><game><path>./Flight of the Amazon Queen/extra.zip</path><name>Wrong data entry</name></game></gameList>')

    def test_preview_and_execute_use_same_launcher_games_and_preserve_backup(self):
        self.fixture()
        xml = self.root / 'gamelist.xml'
        before = xml.read_bytes()
        with patch('httpx.Client.send', side_effect=AssertionError('Offline must not request HTTP')):
            with redirect_stdout(io.StringIO()) as output:
                self.assertTrue(enrich_gamelists(self.config, ['scummvm'], offline=True))
            self.assertIn('1 live games:', output.getvalue())
            self.assertNotIn('SKIP ambiguous', output.getvalue())
            self.assertEqual(xml.read_bytes(), before)
            self.assertFalse(Path(self.config['paths']['database']).exists())
            with redirect_stdout(io.StringIO()):
                self.assertTrue(enrich_gamelists(self.config, ['scummvm'], offline=True, execute=True))
        root = ET.parse(xml).getroot()
        self.assertEqual([g.findtext('path') for g in root.findall('game')], ['./queen.svm'])
        self.assertEqual(root.findtext('game/name'), 'User name')
        self.assertEqual(root.findtext('game/favorite'), 'true')
        self.assertEqual(root.findtext('game/manual'), './manuals/Flight of the Amazon Queen-manual.pdf')
        self.assertEqual(root.findtext('game/image'), './images/queen-image.png')
        self.assertIsNotNone(root.find('folder'))
        self.assertIn('<!--keep-->', xml.read_text())
        self.assertEqual(next((self.root / '.curator-backups').glob('*.xml')).read_bytes(), before)
        games, _ = load_library(self.config, self.mapping, ['scummvm'], ['manual', 'image'])
        self.assertEqual(len(games), 1)
        self.assertEqual(games[0].media['manual'].status, 'linked')
        with sqlite3.connect(self.config['paths']['database']) as db:
            self.assertGreater(db.execute('SELECT COUNT(*) FROM roms').fetchone()[0], 1)
        saved = xml.read_bytes()
        with redirect_stdout(io.StringIO()):
            self.assertTrue(enrich_gamelists(self.config, ['scummvm'], offline=True, execute=True))
        self.assertEqual(xml.read_bytes(), saved)

    def test_bad_launcher_preserves_xml_in_execute_mode(self):
        self.fixture()
        self.file('bad.svm', b'../outside')
        xml = self.root / 'gamelist.xml'
        before = xml.read_bytes()
        with redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
            enrich_gamelists(self.config, ['scummvm'], offline=True, execute=True)
        self.assertEqual(xml.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
