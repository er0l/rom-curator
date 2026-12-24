"""Functional routes preserve execution defaults and keep help free of I/O."""

import argparse
from contextlib import redirect_stdout, redirect_stderr
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core.cli_groups import TOOL_ROUTES, dispatch_grouped_args
from romcurator import build_parser, main


class FunctionalCommandTests(unittest.TestCase):
    def test_all_bare_groups_show_help_without_loading_configuration(self):
        for group in ('inventory', 'import', 'export', 'metadata', 'device', 'roms', 'scrape', 'library', 'media'):
            with self.subTest(group=group), \
                    patch('romcurator.load_config', side_effect=AssertionError('Help must not load config')), \
                    redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main([group]), 0)
                self.assertIn('usage:', output.getvalue())

    def test_every_action_help_is_accessible_without_required_arguments(self):
        parser = build_parser()
        root = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        for group in ('import', 'export', 'metadata', 'device', 'roms', 'scrape'):
            actions = next(a for a in root.choices[group]._actions if isinstance(a, argparse._SubParsersAction))
            for action in actions.choices:
                self.assertTrue(all(mutex._group_actions for mutex in actions.choices[action]._mutually_exclusive_groups))
                with self.subTest(group=group, action=action), \
                        patch('romcurator.load_config', side_effect=AssertionError('Help must not load config')), \
                        redirect_stdout(io.StringIO()) as output:
                    with self.assertRaises(SystemExit) as exited:
                        main([group, action, '--help'])
                    self.assertEqual(exited.exception.code, 0)
                    self.assertIn('usage:', output.getvalue())

    def test_export_sync_dispatch_preserves_preview_and_device_boundaries(self):
        with patch('romcurator.load_config', return_value={}), \
                patch('core.workflows.sync_device', return_value=True) as sync, \
                patch('core.device_reconcile.run_reconciliation', side_effect=AssertionError('Wrong direction')):
            self.assertEqual(main(['export', 'sync', '--device', 'odroidgosuper', '--systems', 'gba,snes',
                                   '--dest', '/media/card/roms']), 0)
        sync.assert_called_once_with({'paths': {}}, 'odroidgosuper', ['gba', 'snes'],
            execute=False, dest='/media/card/roms', media_dest=None, gamelists_dest=None)

    def test_import_metadata_dispatch_preserves_scope_and_explicit_execution(self):
        with patch('romcurator.load_config', return_value={}), \
                patch('core.workflows.sync_device', side_effect=AssertionError('Wrong direction')), \
                patch('core.device_reconcile.run_reconciliation', return_value=True) as reconcile:
            self.assertEqual(main(['import', 'metadata', '--device', 'odroidgosuper', '--systems', 'amigacd32',
                                   '--source', '/media/card/roms', '--report', '/tmp/incoming.json',
                                   '--verbose', '--execute']), 0)
        reconcile.assert_called_once_with({'paths': {}}, 'odroidgosuper', ['amigacd32'],
            execute=True, dest='/media/card/roms', report='/tmp/incoming.json',
            rehash=False, no_hash_cache=False, verbose=True)

    def test_aliases_keep_legacy_arguments_and_mutual_exclusion(self):
        parser = build_parser()
        checks = [
            (['export', 'plan', '--device', 'deck', '--systems', 'gba'], 'explain', 'name', 'deck'),
            (['export', 'transfer', '--device', 'deck'], 'rom-rsync', 'profile', 'deck'),
            (['device', 'add-systems', '--device', 'deck', '--systems', 'gba,snes'], 'profile-add', 'systems', 'gba,snes'),
            (['metadata', 'enrich', '--systems', 'gba'], 'gen-gamelist', 'execute', False),
            (['scrape', 'fetch', '--rom', '/roms/game.zip'], 'scrape-media', 'provider', 'romm'),
            (['roms', 'dedup', '--system', 'gba'], 'dedup-roms', 'execute', False),
            (['import', 'compare', '--source', '/card/gba', '--target', '/master/gba'], 'folder-check', 'source', '/card/gba'),
            (['metadata', 'status', '--systems', 'gba'], 'inventory', 'inventory_action', 'status'),
        ]
        for argv, command, attr, value in checks:
            with self.subTest(argv=argv):
                args = parser.parse_args(argv)
                dispatch_grouped_args(args)
                self.assertEqual(args.command, command)
                self.assertEqual(getattr(args, attr), value)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(['import', 'metadata', '--device', 'deck', '--rehash', '--no-hash-cache'])
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(['export', 'sync', '--device', 'deck', '--reconcile'])
        # Renaming a grouped alias must not mutate the original parser.
        self.assertEqual(parser.parse_args(['device', 'sync', 'deck', '--dest', '/card']).dest, '/card')
        self.assertEqual(parser.parse_args(['folder-check', '/a', '/b']).source, '/a')

    def test_export_plan_requires_a_device_instead_of_choosing_one(self):
        with patch('romcurator.load_config', side_effect=AssertionError('Missing args must fail before config')), \
                redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(['export', 'plan', '--systems', 'gba'])

    def test_folder_comparison_routes_inspect_real_files_without_modifying_them(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, target = root / 'card', root / 'master'
            source.mkdir()
            target.mkdir()
            (source / 'Shared.gba').write_bytes(b'ROM')
            (target / 'Shared.gba').write_bytes(b'ROM')
            (source / 'Incoming.gba').write_bytes(b'new ROM')
            before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
            for group in ('import', 'roms'):
                with self.subTest(group=group), patch('romcurator.load_config', return_value={}), \
                        redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(main([group, 'compare', '--source', str(source), '--target', str(target), '--detail']), 0)
                    self.assertIn('Incoming.gba', output.getvalue())
            self.assertEqual(before, {p: p.read_bytes() for p in root.rglob('*') if p.is_file()})

    def test_metadata_status_uses_saved_catalog_without_provider_requests(self):
        with patch('romcurator.load_config', return_value={}), \
                patch('core.catalog.catalog_report', return_value={}) as report:
            self.assertEqual(main(['metadata', 'status', '--systems', 'gba,snes']), 0)
        report.assert_called_once_with({'paths': {}}, systems=['gba', 'snes'])

    def test_all_original_tools_have_a_functional_route(self):
        from core.tool_catalog import TOOL_GROUPS
        mapped = {tool.command for tools in TOOL_GROUPS.values() for tool in tools}
        self.assertEqual(set(TOOL_ROUTES), mapped - {'inventory'})


if __name__ == '__main__':
    unittest.main()
