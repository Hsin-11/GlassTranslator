from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import glass_translator.core.history as history_module
from glass_translator.core.history import HistoryManager


class HistoryManagerTests(unittest.TestCase):
    def test_in_memory_history_is_bounded_and_newest_first(self):
        manager = HistoryManager(persistent=False)
        for index in range(HistoryManager.MEMORY_LIMIT + 25):
            manager.add(f"original {index}", f"translated {index}", "offline")

        self.assertEqual(len(manager.items), HistoryManager.MEMORY_LIMIT)
        self.assertEqual(manager.items[0]["original"], f"original {HistoryManager.MEMORY_LIMIT + 24}")
        self.assertEqual(manager.items[-1]["original"], "original 25")

    def test_persistent_history_supports_paging_count_and_favorites(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "history.sqlite3"
            with patch.object(history_module, "HISTORY_DB_PATH", database), patch.object(
                history_module, "ensure_app_dir", lambda: None
            ):
                manager = HistoryManager(persistent=True)
                first = manager.add("The first sentence", "جمله اول", "offline")
                second = manager.add("The second sentence", "جمله دوم", "offline")
                third = manager.add("Another line", "خط دیگر", "free_online")
                manager.set_favorite(second["id"], True)

                self.assertEqual(manager.count(), 3)
                self.assertEqual(len(manager.search_page(offset=0, limit=2)), 2)
                self.assertEqual(len(manager.search_page(offset=2, limit=2)), 1)
                self.assertEqual(manager.search_page("second")[0]["id"], second["id"])
                self.assertEqual(manager.search_page(favorites_only=True)[0]["id"], second["id"])
                self.assertEqual(manager.count("sentence"), 2)
                self.assertEqual(len(manager.all_items()), 3)
                self.assertEqual(manager.items[0]["id"], third["id"])
                self.assertEqual(manager.items[-1]["id"], first["id"])

    def test_search_treats_sql_wildcards_as_literal_characters(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "history.sqlite3"
            with patch.object(history_module, "HISTORY_DB_PATH", database), patch.object(
                history_module, "ensure_app_dir", lambda: None
            ):
                manager = HistoryManager(persistent=True)
                manager.add("100% certain", "صد درصد", "offline")
                manager.add("under_score", "آندرلاین", "offline")
                manager.add("ordinary text", "متن معمولی", "offline")

                self.assertEqual(manager.count("%"), 1)
                self.assertEqual(manager.count("_"), 1)

    def test_disabling_persistence_removes_database_and_keeps_recent_memory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "history.sqlite3"
            with patch.object(history_module, "HISTORY_DB_PATH", database), patch.object(
                history_module, "ensure_app_dir", lambda: None
            ):
                manager = HistoryManager(persistent=True)
                item = manager.add("Hello", "سلام", "offline")
                self.assertTrue(database.exists())
                manager.set_persistent(False)

                self.assertFalse(database.exists())
                self.assertFalse(manager.persistent)
                self.assertEqual(manager.items[0]["id"], item["id"])

    def test_clear_removes_database_records_and_memory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database = Path(temp_dir) / "history.sqlite3"
            with patch.object(history_module, "HISTORY_DB_PATH", database), patch.object(
                history_module, "ensure_app_dir", lambda: None
            ):
                manager = HistoryManager(persistent=True)
                manager.add("Hello", "سلام", "offline")
                manager.clear()
                self.assertEqual(manager.count(), 0)
                self.assertEqual(manager.items, [])


if __name__ == "__main__":
    unittest.main()
