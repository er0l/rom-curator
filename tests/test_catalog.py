"""Master catalog observes ROMs/media without changing the library or decisions."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import yaml

from core.catalog import _catalog_lock, catalog_report, run_catalog, verify_catalog
from core.database import InventoryDatabase
from romcurator import main, build_parser

PNG = b'\x89PNG\r\n\x1a\n' + b'valid fixture image' * 3


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.master = self.root / 'master'
        for name in ('snes', 'dos', 'bios'):
            (self.master / name).mkdir(parents=True)
        mappings = self.root / 'mappings'
        (mappings / 'layouts').mkdir(parents=True)
        (mappings / 'systems.yaml').write_text('snes: {nas: snes}\ndos: {nas: dos, folder_based: true}\nbios: {nas: bios}\n')
        (mappings / 'layouts/batocera.yaml').write_text('snes: [snes]\ndos: [dos]\n')
        self.database = self.root / 'catalog.sqlite'
        self.config = {'_config_dir': str(self.root), 'paths': {
            'roms': str(self.master), 'database': str(self.database),
            'mappings': str(mappings / 'systems.yaml'), 'reports': str(self.root / 'reports')},
            'scan': {}}
        (self.master / 'snes/Game.sfc').write_bytes(b'game data')
        (self.master / 'snes/Unlisted.sfc').write_bytes(b'unlisted data')
        (self.master / 'snes/images').mkdir()
        (self.master / 'snes/images/Game-image.png').write_bytes(PNG)
        (self.master / 'snes/gamelist.xml').write_text('<gameList><game custom="keep"><path>./Game.sfc</path><name>My title</name><desc>Description</desc><image>./images/Game-image.png</image><favorite>true</favorite><playcount>12</playcount><lastplayed>20261223T000000</lastplayed></game></gameList>')
        (self.master / 'bios/firmware.bin').write_bytes(b'firmware')
        (self.master / 'snes/saves').mkdir()
        (self.master / 'snes/saves/Game.srm').write_bytes(b'personal')

    def scan(self, **kwargs):
        return run_catalog(self.config, progress=lambda *a, **k: None, **kwargs)

    def query(self, sql, params=()):
        with sqlite3.connect(self.database) as c:
            c.row_factory = sqlite3.Row
            return [dict(r) for r in c.execute(sql, params)]

    def snapshot(self):
        return {p.relative_to(self.master): p.read_bytes() for p in self.master.rglob('*') if p.is_file()}

    def test_scan_creates_catalog_candidates_links_and_unlisted_games_without_writes(self):
        before = self.snapshot()
        result = self.scan()
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.query("SELECT * FROM catalog_games WHERE status='present'")), 2)
        self.assertEqual(self.query('SELECT status FROM catalog_media')[0]['status'], 'linked')
        fields = {r['field'] for r in self.query('SELECT field FROM catalog_metadata')}
        self.assertEqual(fields, {'name', 'desc'})
        sanitized = self.query('SELECT sanitized_xml FROM catalog_xml')[0]['sanitized_xml']
        self.assertNotIn('favorite', sanitized)
        self.assertNotIn('playcount', sanitized)
        self.assertIn('custom="keep"', sanitized)
        self.assertFalse(self.query("SELECT * FROM catalog_files WHERE system='bios' OR path LIKE '%saves%'"))
        self.assertFalse(self.query('SELECT * FROM catalog_files WHERE sha256 IS NOT NULL'))

    def test_rebuild_preserves_romm_classification_and_identity(self):
        with InventoryDatabase(self.database) as db:
            db.initialize()
            db.connection.execute("INSERT INTO romm_roms(romm_id,name) VALUES(1,'Retained ROMM')")
            db.connection.commit()
        self.scan()
        library = self.query("SELECT value FROM catalog_meta WHERE key='library_id'")
        self.scan()
        self.assertEqual(library, self.query("SELECT value FROM catalog_meta WHERE key='library_id'"))
        self.assertEqual(self.query('SELECT name FROM romm_roms')[0]['name'], 'Retained ROMM')
        self.assertEqual(len(self.query('SELECT * FROM catalog_runs')), 2)

    def test_update_reuses_xml_and_scoped_missing_keeps_history(self):
        self.scan()
        (self.master / 'snes/Unlisted.sfc').unlink()
        with patch('core.catalog.read_gamelist', side_effect=AssertionError('Unchanged XML should be cached')):
            result = self.scan(systems=['snes'], update=True)
        self.assertEqual(result['changed'], 0)
        self.assertEqual(self.query("SELECT status FROM catalog_files WHERE path='snes/Unlisted.sfc'")[0]['status'], 'missing')
        self.assertEqual(self.query("SELECT status FROM catalog_games WHERE path='snes/Unlisted.sfc'")[0]['status'], 'missing')
        self.assertEqual(len(self.query('SELECT * FROM roms')), 1)

    def test_failed_system_does_not_publish_partial_observations_or_missing(self):
        self.scan()
        before = self.query('SELECT * FROM catalog_files ORDER BY path')
        (self.master / 'snes/Unlisted.sfc').unlink()
        with patch('core.catalog._walk', side_effect=OSError('Unreadable subtree')):
            result = self.scan(update=True)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(before, self.query('SELECT * FROM catalog_files ORDER BY path'))
        self.assertEqual(self.query("SELECT status FROM catalog_systems WHERE system='snes'")[0]['status'], 'error')

    def test_malformed_xml_does_not_block_filesystem_catalog(self):
        (self.master / 'snes/gamelist.xml').write_text('<broken')
        result = self.scan()
        self.assertEqual(result['metadata_errors'], 1)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(len(self.query("SELECT * FROM catalog_files WHERE kind='rom_component'")), 2)
        self.assertFalse(self.query('SELECT * FROM catalog_metadata'))
        self.assertEqual(self.query("SELECT status FROM catalog_systems WHERE system='snes'")[0]['status'], 'metadata_error')

    def test_missing_root_or_system_is_unavailable_not_mass_deletion(self):
        self.scan()
        moved = self.root / 'moved'
        (self.master / 'snes').rename(moved)
        self.scan(update=True)
        self.assertEqual(self.query("SELECT status FROM catalog_systems WHERE system='snes'")[0]['status'], 'unavailable')
        self.assertTrue(all(r['status'] == 'present' for r in self.query('SELECT status FROM catalog_files')))
        self.master.rename(self.root / 'offline')
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            self.scan(update=True)

    def test_folder_game_counts_full_payload_including_image_data(self):
        (self.master / 'dos/My Game').mkdir()
        (self.master / 'dos/My Game/main.exe').write_bytes(b'exe')
        (self.master / 'dos/My Game/texture.png').write_bytes(b'engine texture')
        self.scan()
        self.assertEqual(len(self.query("SELECT * FROM catalog_games WHERE system='dos'")), 1)
        self.assertEqual(len(self.query("SELECT * FROM catalog_game_files WHERE system='dos'")), 2)
        self.assertTrue(all(r['kind'] == 'rom_component' for r in self.query("SELECT kind FROM catalog_files WHERE system='dos'")))

    def test_disc_components_are_not_counted_as_independent_unlisted_games(self):
        (self.master / 'snes/Disc.cue').write_text('FILE "Track.bin" BINARY\n')
        (self.master / 'snes/Track.bin').write_bytes(b'track')
        self.scan()
        games = {r['path'] for r in self.query('SELECT path FROM catalog_games')}
        self.assertIn('snes/Disc.cue', games)
        self.assertNotIn('snes/Track.bin', games)
        self.assertEqual(len(self.query("SELECT * FROM catalog_game_files WHERE game_path='snes/Disc.cue'")), 2)

    def test_verify_caches_hashes_and_detects_observation_changes(self):
        self.scan()
        quiet = lambda *a, **k: None
        first = verify_catalog(self.config, ['snes'], progress=quiet)
        self.assertEqual(first['hashed'], 2)
        second = verify_catalog(self.config, ['snes'], progress=quiet)
        self.assertEqual(second['reused'], 2)
        self.assertFalse(second.get('hashed'))
        self.assertTrue(self.query('SELECT manifest_sha256 FROM catalog_games')[0]['manifest_sha256'])
        (self.master / 'snes/Game.sfc').write_bytes(b'changed data')
        result = verify_catalog(self.config, ['snes'], progress=quiet)
        self.assertEqual(result['errors'], 1)
        self.scan(update=True)
        result = verify_catalog(self.config, ['snes'], progress=quiet)
        self.assertEqual(result['hashed'], 1)
        self.assertEqual(result['reused'], 1)

    def test_catalog_report_is_read_only_and_scoped(self):
        self.scan()
        with patch('core.catalog._walk', side_effect=AssertionError('Report must not scan')):
            result = catalog_report(self.config, ['snes'], progress=lambda *a, **k: None)
        self.assertEqual(result['totals']['game_entries_present'], 2)
        self.assertEqual(result['media_links']['linked'], 1)
        self.assertEqual([s['system'] for s in result['systems']], ['snes'])

    def test_catalog_report_formats_tables_and_keeps_numeric_json(self):
        self.scan()
        output = io.StringIO()
        with redirect_stdout(output):
            result = catalog_report(self.config, ['snes'])
        rendered = output.getvalue()
        self.assertIn('Systems', rendered)
        self.assertIn('Images', rendered)
        self.assertIn('Metadata and checks', rendered)
        self.assertNotIn('files=', rendered)
        self.assertIn('Size:', rendered)
        self.assertIsInstance(result['totals']['bytes'], int)
        self.assertEqual(result['system_totals']['snes']['files'], result['totals']['files'])
        self.assertEqual(result['system_totals']['snes']['game_entries_present'], 2)
        from core.catalog_reporting import render_catalog_report
        result['database'] = '/tmp/[bold]literal[/bold].sqlite'
        self.assertIn(result['database'], render_catalog_report(result))
        with patch('core.catalog_reporting.Console', None):
            plain = render_catalog_report(result)
        self.assertIn('System', plain)
        self.assertIn('snes', plain)
        self.assertIn(' | ', plain)

    def test_catalog_report_issues_use_latest_observation_per_selected_system(self):
        xml = self.master / 'snes/gamelist.xml'
        xml.write_text(xml.read_text().replace('</gameList>',
            '<game><path>./Missing.sfc</path></game></gameList>'))
        (self.master / 'unknown-system').mkdir()
        self.scan()
        (self.master / 'dos/gamelist.xml').write_text('<broken')
        self.scan(systems=['dos'], update=True)
        quiet = lambda *a, **k: None
        report = catalog_report(self.config, ['snes'], progress=quiet)
        self.assertEqual(report['issues_by_kind'], {'game_payload_missing': 1})
        self.assertEqual(report['library_issues_by_kind'], {})
        self.assertEqual(catalog_report(self.config, ['dos'], progress=quiet)['issues_by_kind'],
                         {'gamelist_unreadable': 1})
        self.assertEqual(catalog_report(self.config, progress=quiet)['issues_by_kind'],
                         {'game_payload_missing': 1, 'gamelist_unreadable': 1})
        xml.write_text('<gameList/>')
        self.scan(systems=['snes'], update=True)
        self.assertEqual(catalog_report(self.config, ['snes'], progress=quiet)['issues_by_kind'], {})

    def test_bare_inventory_shows_help_without_loading_config_or_scanning(self):
        with patch('romcurator.load_config', side_effect=AssertionError('Help must not load config')), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['inventory']), 0)
        self.assertIn('usage:', output.getvalue())
        self.assertIn('status --systems gba', output.getvalue())

    def test_status_reports_without_scanning_or_writing(self):
        self.scan()
        config = self.root / 'config.yaml'
        config.write_text(yaml.safe_dump(self.config))
        before = self.database.read_bytes()
        with patch('core.catalog.run_catalog', side_effect=AssertionError('Must not scan')), \
                patch('romcurator.run_inventory', side_effect=AssertionError('Must not scan')), \
                redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(['--config', str(config), 'inventory', 'status', '--systems', 'snes']), 0)
            self.assertEqual(main(['--config', str(config), 'inventory', 'status']), 0)
        self.assertEqual(self.database.read_bytes(), before)
        self.assertIn('Saved observations', output.getvalue())

    def test_inventory_action_help_lists_parameters_without_loading_config(self):
        for action, options in {'status': ['--systems', '--json'],
                                'report': ['--systems', '--json'],
                                'scan': ['--systems', '--verbose'],
                                'update': ['--systems', '--verbose'],
                                'verify': ['--systems', '--rehash'],
                                'check': ['--target', '--require-present'],
                                'compare': ['name'], 'systems': ['--help']}.items():
            with self.subTest(action=action), \
                    patch('romcurator.load_config', side_effect=AssertionError('Help must not load config')), \
                    redirect_stdout(io.StringIO()) as output:
                with self.assertRaises(SystemExit) as exited:
                    main(['inventory', action, '--help'])
                self.assertEqual(exited.exception.code, 0)
                for option in options:
                    self.assertIn(option, output.getvalue())

    def test_cli_namespace_and_legacy_aliases(self):
        config = self.root / 'config.yaml'
        config.write_text(yaml.safe_dump(self.config))
        prefix = ['--config', str(config)]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(prefix + ['inventory', 'scan', '--systems', 'snes']), 0)
            self.assertEqual(main(prefix + ['inventory', 'update', '--systems', 'snes']), 0)
            self.assertEqual(main(prefix + ['inventory', 'report']), 0)
            self.assertEqual(main(prefix + ['inventory', 'verify', '--systems', 'snes']), 0)
        parser = build_parser()
        for command in (['inventory', '--systems', 'snes'], ['arcade-import', '--xml', 'mame.xml'],
                        ['metadata', 'import-arcade', '--xml', 'mame.xml'], ['inventory', 'systems'],
                        ['inventory', 'compare', 'handheld'], ['inventory', 'check']):
            parser.parse_args(command)
        with patch('core.arcade.run_arcade_import') as import_arcade:
            self.assertEqual(main(prefix + ['metadata', 'import-arcade', '--xml', 'mame.xml']), 0)
        import_arcade.assert_called_once()

    def test_shared_parent_xml_and_nested_system_ownership(self):
        mappings = self.root / 'mappings/systems.yaml'
        mappings.write_text('arcade: {nas: arcade}\nmame2003: {nas: arcade/mame2003}\n')
        nested = self.master / 'arcade/mame2003'
        nested.mkdir(parents=True)
        (nested / 'Game.zip').write_bytes(b'arcade ROM')
        (self.master / 'arcade/images').mkdir()
        (self.master / 'arcade/images/Game-image.png').write_bytes(PNG)
        (self.master / 'arcade/gamelist.xml').write_text('<gameList><game><path>./mame2003/Game.zip</path><desc>Shared XML</desc><image>./images/Game-image.png</image></game></gameList>')
        (self.root / 'mappings/layouts/batocera.yaml').write_text('arcade: [mame]\nmame2003: [mame]\n')
        result = self.scan(systems=['arcade', 'mame2003'])
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(self.query('SELECT system FROM catalog_games')[0]['system'], 'mame2003')
        self.assertEqual(self.query('SELECT status FROM catalog_media')[0]['status'], 'linked')
        self.assertEqual(len(self.query("SELECT * FROM catalog_files WHERE path LIKE '%Game.zip'")), 1)

    def test_duplicate_xml_candidates_preserved_in_source_snapshot(self):
        xml = self.master / 'snes/gamelist.xml'
        xml.write_text(xml.read_text().replace('</gameList>', '<game><path>./Game.sfc</path><desc>Other description</desc></game></gameList>'))
        self.scan()
        snapshot = self.query('SELECT sanitized_xml FROM catalog_xml')[0]['sanitized_xml']
        self.assertIn('Description', snapshot)
        self.assertIn('Other description', snapshot)
        self.assertEqual(len(self.query("SELECT * FROM catalog_issues WHERE kind='duplicate_xml_path'")), 1)
        self.assertEqual(len(self.query("SELECT * FROM catalog_games WHERE path='snes/Game.sfc'")), 1)

    def test_unmapped_folder_reported_and_concurrent_writer_refused(self):
        (self.master / 'unknown-system').mkdir()
        result = self.scan()
        self.assertEqual(result['unmapped_folders'], 1)
        self.assertEqual(result['status'], 'partial')
        with _catalog_lock(self.database), self.assertRaisesRegex(ValueError, 'Another catalog'):
            self.scan()

    def test_verified_hash_coverage_invalidated_when_live_observation_changes(self):
        self.scan()
        quiet = lambda *a, **k: None
        verify_catalog(self.config, ['snes'], progress=quiet)
        (self.master / 'snes/Game.sfc').write_bytes(b'changed')
        verify_catalog(self.config, ['snes'], progress=quiet)
        report = catalog_report(self.config, ['snes'], progress=quiet)
        self.assertEqual(report['totals']['verified_file_hashes'], 1)

    def test_unsafe_xml_reference_is_reported_without_following_symlink(self):
        (self.root / 'outside.sfc').write_bytes(b'outside')
        (self.master / 'snes/External.sfc').symlink_to(self.root / 'outside.sfc')
        xml = self.master / 'snes/gamelist.xml'
        xml.write_text(xml.read_text().replace('</gameList>', '<game><path>./External.sfc</path><desc>Unsafe reference</desc></game></gameList>'))
        result = self.scan()
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(len(self.query('SELECT * FROM catalog_games')), 2)
        self.assertEqual(len(self.query("SELECT * FROM catalog_issues WHERE kind='unsafe_game_reference'")), 1)
        self.assertFalse(self.query("SELECT * FROM catalog_files WHERE path LIKE '%External%'"))

    def test_directory_launcher_includes_data_and_excludes_nested_gamelist(self):
        folder = self.master / 'dos/Folder'
        folder.mkdir()
        (folder / 'run.exe').write_bytes(b'launcher')
        (folder / 'data.bin').write_bytes(b'game data')
        (folder / 'gamelist.xml').write_text('<gameList/>')
        (self.master / 'dos/gamelist.xml').write_text('<gameList><game><path>./Folder/run.exe</path></game></gameList>')
        self.scan()
        members = {r['file_path'] for r in self.query("SELECT file_path FROM catalog_game_files WHERE system='dos'")}
        self.assertEqual(members, {'dos/Folder/run.exe', 'dos/Folder/data.bin'})

    def test_update_reuses_only_unchanged_media_validation(self):
        self.scan()
        with patch('core.catalog.valid_media', side_effect=AssertionError('Media validation should be reused')):
            self.scan(update=True)
        image = self.master / 'snes/images/Game-image.png'
        image.write_bytes(b'<html>not an image anymore</html>')
        self.scan(update=True)
        self.assertEqual(self.query('SELECT status FROM catalog_media')[0]['status'], 'invalid')


if __name__ == '__main__':
    unittest.main()
