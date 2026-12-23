"""Shared dashboard/report counts across flat, folder-based and nested systems."""

import sqlite3
import unittest

from core.reporting import inventory_overview


class ReportingOverviewTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE roms (system TEXT, filename TEXT, relative_path TEXT, size INTEGER)")
        self.mappings = {"snes": {"nas": "snes"}, "dos": {"nas": "dos", "folder_based": True},
                         "mame2003-plus": {"nas": "arcade/mame2003-plus"},
                         "scummvm": {"nas": "collections/scummvm", "folder_based": True}}
        rows = [("snes", "snes/Collection/GameA.zip", 10), ("snes", "snes/Collection/GameB.zip", 20),
                ("dos", "dos/Doom/game.exe", 1), ("dos", "dos/Doom/data.wad", 2), ("dos", "dos/Flat.zip", 3),
                ("mame2003-plus", "arcade/mame2003-plus/a.zip", 4), ("mame2003-plus", "arcade/mame2003-plus/b.zip", 5),
                ("scummvm", "collections/scummvm/Game/a.dat", 6), ("scummvm", "collections/scummvm/Game/b.dat", 7),
                ("unknown", "unknown/Collection/Other.zip", 8)]
        self.db.executemany("INSERT INTO roms VALUES (?,?,?,?)",
                            [(system, path.rsplit("/", 1)[-1], path, size) for system, path, size in rows])

    def test_only_folder_based_systems_collapse_game_data_files(self):
        result = inventory_overview(self.db, self.mappings)
        self.assertEqual((result.games, result.files, result.size), (8, 10, 66))
        counts = {row.system: (row.games, row.files) for row in result.systems}
        self.assertEqual(counts["snes"], (2, 2))
        self.assertEqual(counts["dos"], (2, 3))
        self.assertEqual(counts["mame2003-plus"], (2, 2))
        self.assertEqual(counts["scummvm"], (1, 2))

    def test_scoped_summary_keeps_other_systems_out(self):
        result = inventory_overview(self.db, self.mappings, ["dos"])
        self.assertEqual((result.games, result.files, result.size), (2, 3, 6))
        self.assertEqual([row.system for row in result.systems], ["dos"])

    def test_empty_inventory_and_missing_mapping_are_supported(self):
        self.assertEqual(inventory_overview(self.db).games, 10)
        self.db.execute("DELETE FROM roms")
        result = inventory_overview(self.db, self.mappings)
        self.assertEqual((result.games, result.files, result.size, result.systems), (0, 0, 0, ()))
