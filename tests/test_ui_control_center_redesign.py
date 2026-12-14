"""Source-level contracts for the redesigned Glass Translator settings hub."""
from __future__ import annotations

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI_SOURCE = ROOT / "glass_translator" / "ui" / "main_window.py"


class ControlCenterRedesignContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = UI_SOURCE.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.settings_class = next(
            node for node in cls.tree.body
            if isinstance(node, ast.ClassDef) and node.name == "SettingsDialog"
        )
        cls.methods = {
            node.name: node for node in cls.settings_class.body
            if isinstance(node, ast.FunctionDef)
        }

    def method_source(self, name: str) -> str:
        return ast.get_source_segment(self.source, self.methods[name]) or ""

    def test_overview_is_first_navigation_page(self):
        build = self.method_source("_build")
        self.assertIn("self._build_overview_page()", build)
        self.assertLess(build.index("self._build_overview_page()"), build.index("# 1. Appearance"))
        overview = self.method_source("_build_overview_page")
        self.assertIn('"نمای کلی"', overview)
        self.assertIn("overviewMetricCard", self.source)

    def test_navigation_rail_is_on_left_and_content_is_on_right(self):
        build = self.method_source("_build")
        self.assertIn('content_row.setObjectName("settingsContentRow")', build)
        self.assertIn("content_row.setDirection(QBoxLayout.Direction.LeftToRight)", build)
        self.assertIn('"translation": 2', build)
        self.assertNotIn('"تشخیص متن")', build)
        self.assertNotIn("ocr_page", build)
        self.assertIn('self._add_scroll_tab(advanced_page, "settings", "عملکرد و عیب‌یابی")', build)
        self.assertIn('self.profile_combo = QComboBox()', build)
        self.assertIn('ocr_form.addRow("پروفایل تشخیص متن", self.profile_combo)', build)

    def test_rtl_pass_preserves_left_navigation_and_left_brand_mark(self):
        rtl = self.method_source("_apply_control_center_rtl")
        self.assertIn('row_layout.objectName() in {"settingsHeaderRow", "settingsContentRow"}', rtl)
        self.assertIn("row_layout.setDirection(QBoxLayout.Direction.LeftToRight)", rtl)
        self.assertIn("row_layout.setDirection(QBoxLayout.Direction.RightToLeft)", rtl)

    def test_navigation_list_is_rtl_and_has_vertical_scroll(self):
        build = self.method_source("_build")
        self.assertIn('self.nav.setLayoutDirection(Qt.LayoutDirection.RightToLeft)', build)
        self.assertIn('self.nav.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)', build)
        self.assertIn('self.nav.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)', build)
        self.assertIn('item.setTextAlignment(', self.method_source("_add_scroll_tab"))
        self.assertIn('Qt.AlignmentFlag.AlignAbsolute', self.method_source("_add_scroll_tab"))

    def test_gt_brand_mark_is_kept_on_physical_left_of_header(self):
        build = self.method_source("_build")
        self.assertIn('header_card.setLayoutDirection(Qt.LayoutDirection.LeftToRight)', build)
        self.assertIn('header_layout.setDirection(QBoxLayout.Direction.LeftToRight)', build)
        self.assertIn('header_layout.setObjectName("settingsHeaderRow")', build)

    def test_header_brand_uses_glass_translator_ico_instead_of_text_mark(self):
        build = self.method_source("_build")
        self.assertIn('_ui_resource_path("assets/glass_translator.ico")', build)
        self.assertIn("brand_mark.setPixmap(brand_pixmap)", build)
        self.assertNotIn('brand_mark = QLabel("GT")', build)
        self.assertTrue((ROOT / "assets" / "glass_translator.ico").is_file())


    def test_header_keeps_gt_on_left_and_persian_heading_on_right(self):
        build = self.method_source("_build")
        self.assertIn('header_card.setLayoutDirection(Qt.LayoutDirection.LeftToRight)', build)
        self.assertIn('header_layout.setDirection(QBoxLayout.Direction.LeftToRight)', build)
        self.assertIn('brand_mark.setObjectName("settingsBrandMark")', build)
        self.assertIn('header_layout.addWidget(brand_mark)', build)
        self.assertIn('header_layout.addLayout(heading_box, 1)', build)
        self.assertNotIn("header_meta", build)
        self.assertNotIn("theme_badge", build)
        self.assertNotIn("header_engine_badge", build)

    def test_overview_remains_the_single_source_for_engine_and_theme_summary(self):
        overview = self.method_source("_build_overview_page")
        self.assertIn('"موتور ترجمه"', overview)
        self.assertIn('"پوسته برنامه"', overview)
        refresh = self.method_source("_refresh_selected_engine_summary")
        self.assertIn("self.active_engine_value.setText", refresh)
        self.assertNotIn("header_engine_badge", refresh)

    def test_each_translation_engine_has_a_separate_detail_page(self):
        source = self.method_source("_build_translation_center")
        for mode in (
            "free_online", "google", "local", "offline",
            "offline_nllb", "offline_nllb_quality",
        ):
            self.assertIn(f'self._add_engine_detail("{mode}"', source)
        self.assertIn("self.engine_stack = QStackedWidget", source)
        self.assertIn("self.mode_combo.hide()", source)

    def test_clicking_engine_card_selects_it_without_opening_settings(self):
        create = self.method_source("_create_engine_card")
        select = self.method_source("_select_engine")
        open_settings = self.method_source("_open_engine_settings")
        self.assertIn("EngineCardFrame()", create)
        self.assertIn("card.clicked.connect", create)
        self.assertIn("_select_engine(selected)", create)
        self.assertIn("_open_engine_settings(selected)", create)
        self.assertIn("self.engine_stack.setCurrentIndex(0)", select)
        self.assertNotIn("engine_detail_indices", select)
        self.assertIn("engine_detail_indices.get(mode, 1)", open_settings)
        self.assertIn('self.navigation_rows["translation"]', open_settings)

    def test_engine_overview_does_not_show_nllb_only_controls(self):
        source = self.method_source("_show_engine_overview")
        self.assertIn("self.engine_stack.setCurrentIndex(0)", source)
        self.assertIn("self.nllb_common_section.setVisible(False)", source)

    def test_model_status_check_is_deferred_until_translation_page_is_opened(self):
        source = self.method_source("_on_navigation_changed")
        self.assertIn("QTimer.singleShot(0, self._refresh_nllb_model_status_once)", source)
        self.assertIn('self.navigation_rows["translation"]', source)

    def test_shortcut_keys_are_action_buttons(self):
        build = self.method_source("_build")
        self.assertIn('shortcut_button = QPushButton(shortcut)', build)
        self.assertIn('self.shortcut_requested.emit(key)', build)
        self.assertIn('self.shortcut_buttons[shortcut] = shortcut_button', build)

    def test_dashboard_and_engine_cards_have_theme_aware_styles(self):
        style = self.method_source("_apply_theme_style")
        for selector in (
            "QFrame#overviewHero", "QFrame#overviewMetricCard", "QFrame#engineCard",
            'QFrame#engineCard[active="true"]', "QPushButton#engineCardAction",
            "QFrame#activeEnginePanel",
        ):
            self.assertIn(selector, style)


    def test_theme_refresh_icons_match_the_five_navigation_pages(self):
        style = self.method_source("_apply_theme_style")
        update = self.method_source("_update_navigation_icons")
        expected = '("home", "sun", "languages", "history", "settings")'
        self.assertIn(f"nav_icons = {expected}", style)
        self.assertIn(f"names = {expected}", update)

    def test_dashboard_values_follow_selected_mode_profile_and_theme(self):
        source = self.method_source("_refresh_overview")
        self.assertIn("self.mode_combo.currentData()", source)
        self.assertIn("self.profile_combo.currentData()", source)
        self.assertIn('self.settings.get("theme", "روشن")', source)


if __name__ == "__main__":
    unittest.main()
