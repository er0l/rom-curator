"""Media cleanup protects explicit XML ownership before filename heuristics."""

from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core.inventory import run_inventory
from tools.clean_media import run_clean_media


class CleanMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.roms = self.base / 'roms'
        self.system = self.roms / 'snes'
        self.system.mkdir(parents=True)
        (self.system / 'Game.sfc').write_bytes(b'fixture ROM')
        excluded = self.base / 'excluded.yaml'
        excluded.write_text('media: [pdf, png, jpg, xml]\n')
        self.config = {'paths': {'roms': str(self.roms),
                                 'database': str(self.base / 'inventory.sqlite'),
                                 'recycle_bin': str(self.base / 'recycle')},
                       'scan': {'excluded_extensions': str(excluded)}}
        self.mappings = {'snes': {'nas': 'snes'}}
        self.inventory()

    def inventory(self):
        with redirect_stdout(io.StringIO()):
            run_inventory(self.config, systems=list(self.mappings), mappings=self.mappings)

    def file(self, relative, data=b'fixture media'):
        path = self.system / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def clean(self, **kwargs):
        with redirect_stdout(io.StringIO()):
            return run_clean_media(self.config, systems=['snes'], mappings=self.mappings, **kwargs)

    def test_referenced_custom_manual_survives_preview_and_execution(self):
        manual = self.file('manuals/Different booklet.pdf')
        orphan = self.file('manuals/Unowned.pdf')
        self.file('gamelist.xml', b'<gameList><game><path>./Game.sfc</path><manual>./manuals/Different booklet.pdf</manual></game></gameList>')
        preview = self.clean()
        self.assertEqual((preview.orphaned, preview.moved), (1, 0))
        self.assertTrue(orphan.exists())
        result = self.clean(execute=True)
        self.assertEqual((result.orphaned, result.moved), (1, 1))
        self.assertTrue(manual.exists())
        self.assertFalse(orphan.exists())
        self.assertEqual((self.base / 'recycle/roms/snes/manuals/Unowned.pdf').read_bytes(), b'fixture media')

    def test_explicit_links_override_superseded_and_png_preference(self):
        plain = self.file('images/Game.png')
        jpg = self.file('images/Game-image.jpg')
        self.file('images/Game-image.png')
        self.file('gamelist.xml', b'<gameList><game><path>./Game.sfc</path><image>./images/Game.png</image><thumbnail>./images/Game-image.jpg</thumbnail></game></gameList>')
        result = self.clean(remove_superseded=True, prefer_png=True, execute=True)
        self.assertEqual((result.orphaned, result.superseded, result.png_preferred, result.moved), (0, 0, 0, 0))
        self.assertTrue(plain.exists())
        self.assertTrue(jpg.exists())

    def test_custom_fields_attributes_absolute_and_case_variant_paths_are_protected(self):
        image = self.file('images/Custom.png')
        manual = self.file('manuals/Custom.pdf')
        self.file('gamelist.xml', ('<gameList custom="' + str(image) + '"><game><extra>./MANUALS/Custom.pdf</extra></game></gameList>').encode())
        result = self.clean(execute=True)
        self.assertEqual(result.moved, 0)
        self.assertTrue(image.exists())
        self.assertTrue(manual.exists())

    def test_shared_child_gamelist_protects_parent_media(self):
        child = self.system / 'child'
        child.mkdir()
        (child / 'Other.sfc').write_bytes(b'ROM')
        self.mappings['child'] = {'nas': 'snes/child'}
        manual = self.file('manuals/Shared booklet.pdf')
        (child / 'gamelist.xml').write_text('<gameList><game><manual>../manuals/Shared booklet.pdf</manual></game></gameList>')
        self.inventory()
        result = self.clean(execute=True)
        self.assertEqual(result.moved, 0)
        self.assertTrue(manual.exists())

    def test_malformed_gamelist_stops_cleanup_before_any_moves(self):
        orphan = self.file('manuals/Unowned.pdf')
        self.file('gamelist.xml', b'<gameList><game>')
        with self.assertRaisesRegex(ValueError, 'Cannot read gamelist references'):
            self.clean(execute=True)
        self.assertTrue(orphan.exists())
        self.assertFalse((self.base / 'recycle').exists())

    def test_symlink_gamelist_is_refused(self):
        orphan = self.file('manuals/Unowned.pdf')
        other = self.base / 'other.xml'
        other.write_text('<gameList/>')
        (self.system / 'gamelist.xml').symlink_to(other)
        with self.assertRaisesRegex(ValueError, 'Symlink'):
            self.clean(execute=True)
        self.assertTrue(orphan.exists())

    def test_changed_or_new_gamelist_stops_cleanup_before_moves(self):
        orphan = self.file('manuals/Unowned.pdf')
        for existed in (False, True):
            with self.subTest(existed=existed):
                xml = self.system / 'gamelist.xml'
                if existed:
                    xml.write_text('<gameList/>')
                else:
                    xml.unlink(missing_ok=True)
                def change_xml(*args):
                    xml.write_text('<gameList><game><manual>./manuals/Unowned.pdf</manual></game></gameList>')
                with patch('tools.clean_media._print_plan', side_effect=change_xml):
                    with self.assertRaisesRegex(ValueError, 'Gamelist changed'):
                        self.clean(execute=True)
                self.assertTrue(orphan.exists())
                self.assertFalse((self.base / 'recycle').exists())

    def test_no_xml_keeps_existing_orphan_cleanup_behavior(self):
        kept = self.file('manuals/Game-manual.pdf')
        orphan = self.file('manuals/Unowned.pdf')
        result = self.clean(execute=True)
        self.assertEqual((result.orphaned, result.moved), (1, 1))
        self.assertTrue(kept.exists())
        self.assertFalse(orphan.exists())


if __name__ == '__main__':
    unittest.main()
