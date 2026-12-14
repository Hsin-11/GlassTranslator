from __future__ import annotations

import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI_SOURCE_PATH = ROOT / "glass_translator" / "ui" / "main_window.py"


class UiTextDirectionContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = UI_SOURCE_PATH.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.classes = {
            node.name: node for node in cls.tree.body if isinstance(node, ast.ClassDef)
        }

    def method_source(self, class_name: str, method_name: str) -> str:
        node = self.classes[class_name]
        method = next(
            child for child in node.body
            if isinstance(child, ast.FunctionDef) and child.name == method_name
        )
        return ast.get_source_segment(self.source, method) or ""

    def test_status_log_uses_language_aware_block_alignment(self):
        source = self.method_source("StatusLogDialog", "append_entry")
        self.assertIn("is_rtl_text(message)", source)
        self.assertIn("block_format.setAlignment", source)
        self.assertIn("block_format.setLayoutDirection", source)

    def test_status_log_document_uses_rtl_default_for_internal_text(self):
        source = self.method_source("StatusLogDialog", "_build")
        self.assertIn("self.log.document().defaultTextOption()", source)
        self.assertIn("default_text_option.setTextDirection(Qt.LayoutDirection.RightToLeft)", source)
        self.assertIn("default_text_option.setAlignment(", source)
        self.assertIn("Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute", source)
        self.assertIn("self.log.document().setDefaultTextOption(default_text_option)", source)

    def test_control_center_applies_rtl_to_form_rows_and_horizontal_layouts(self):
        source = self.method_source("SettingsDialog", "_apply_control_center_rtl")
        self.assertIn("self.setLayoutDirection(Qt.LayoutDirection.RightToLeft)", source)
        self.assertIn("row_layout.setDirection(QBoxLayout.Direction.RightToLeft)", source)
        self.assertIn('row_layout.objectName() in {"settingsHeaderRow", "settingsContentRow"}', source)
        self.assertIn("row_layout.setDirection(QBoxLayout.Direction.LeftToRight)", source)
        self.assertIn("form.setLabelAlignment(", source)
        self.assertIn("Qt.AlignmentFlag.AlignAbsolute", source)
        self.assertIn("for label in self.findChildren(_QtLabel)", source)
        self.assertIn('label.setProperty("forcePersianDirection", rtl)', source)
        self.assertIn('label.setProperty("autoControlCenterDirection", True)', source)
        self.assertIn("rtl = is_rtl_text(text)", source)
        self.assertIn("label.setAlignment(", source)

    def test_persian_control_center_eyebrows_are_right_aligned(self):
        build = self.method_source("SettingsDialog", "_build")
        self.assertIn('eyebrow.setLayoutDirection(Qt.LayoutDirection.RightToLeft)', build)
        self.assertIn('eyebrow.setAlignment(', build)
        self.assertIn('Qt.AlignmentFlag.AlignAbsolute', build)
        overview = self.method_source("SettingsDialog", "_build_overview_page")
        self.assertIn('eyebrow.setLayoutDirection(Qt.LayoutDirection.RightToLeft)', overview)
        self.assertIn('eyebrow.setAlignment(', overview)
        self.assertIn('Qt.AlignmentFlag.AlignAbsolute', overview)

    def test_persian_text_uses_physical_right_edge_with_align_absolute(self):
        label_init = self.method_source("QLabel", "__init__")
        label_direction = self.method_source("QLabel", "_apply_content_direction")
        control_center = self.method_source("SettingsDialog", "_apply_control_center_rtl")
        self.assertIn("Qt.AlignmentFlag.AlignAbsolute", label_init)
        self.assertIn("Qt.AlignmentFlag.AlignAbsolute", label_direction)
        self.assertIn("alignment = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute", control_center)
        self.assertIn("Qt.AlignmentFlag.AlignAbsolute", control_center)

    def test_control_center_rtl_pass_runs_after_all_controls_are_built(self):
        source = self.method_source("SettingsDialog", "_build")
        self.assertIn("self._apply_control_center_rtl()", source)
        self.assertGreater(source.index("self._apply_control_center_rtl()"), source.index("outer.addWidget(footer)"))

    def test_labels_update_direction_when_text_changes(self):
        source = self.method_source("QLabel", "setText")
        self.assertIn("self._apply_content_direction(text)", source)
        self.assertIn("is_rtl_text(clean_text)", self.method_source("QLabel", "_apply_content_direction"))

    def test_search_and_text_inputs_follow_typed_language(self):
        source = self.method_source("QLineEdit", "__init__")
        self.assertIn("self.textChanged.connect(self._apply_content_direction)", source)

    def test_history_source_and_translation_columns_have_fixed_opposite_directions(self):
        source = self.method_source("HistoryDialog", "_make_card")
        self.assertIn("content.setDirection(QBoxLayout.Direction.LeftToRight)", source)
        self.assertIn("original.setLayoutDirection(Qt.LayoutDirection.LeftToRight)", source)
        self.assertIn("translated.setLayoutDirection(Qt.LayoutDirection.RightToLeft)", source)

    def test_plain_text_prompt_changes_direction_based_on_content(self):
        source = self.method_source("SettingsDialog", "_update_plain_text_direction")
        self.assertIn("editor.document().setDefaultTextOption(option)", source)
        self.assertIn("cursor.mergeBlockFormat(block_format)", source)

    def test_persian_labels_expand_and_anchor_to_the_physical_right_edge(self):
        source = self.method_source("SettingsDialog", "_apply_control_center_rtl")
        self.assertIn("QSizePolicy.Policy.Expanding", source)
        self.assertIn("Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft", source)
        self.assertIn("label.setLayoutDirection(direction)", source)

    def test_header_persian_text_and_brand_follow_rtl_alignment(self):
        build = self.method_source("SettingsDialog", "_build")
        self.assertNotIn("heading_box.setAlignment", build)
        self.assertIn("header_layout.addLayout(heading_box, 1)", build)
        self.assertIn('header_layout.setDirection(QBoxLayout.Direction.LeftToRight)', build)
        self.assertIn('header_card.setLayoutDirection(Qt.LayoutDirection.LeftToRight)', build)
        self.assertIn('title.setAlignment(', build)
        self.assertIn('Qt.AlignmentFlag.AlignAbsolute', build)
        self.assertIn('subtitle.setAlignment(', build)
        self.assertIn('brand_mark.setAlignment(Qt.AlignmentFlag.AlignCenter)', build)


    def test_control_center_pages_and_scroll_areas_are_created_rtl(self):
        page = self.method_source("SettingsDialog", "_page")
        scroll = self.method_source("SettingsDialog", "_add_scroll_tab")
        self.assertIn("page.setLayoutDirection(Qt.LayoutDirection.RightToLeft)", page)
        self.assertIn("scroll.setLayoutDirection(Qt.LayoutDirection.RightToLeft)", scroll)
        self.assertIn("scroll.viewport().setLayoutDirection(Qt.LayoutDirection.RightToLeft)", scroll)
        rtl = self.method_source("SettingsDialog", "_apply_control_center_rtl")
        self.assertIn("parent_widget.setLayoutDirection(Qt.LayoutDirection.RightToLeft)", rtl)

    def test_control_center_forces_persian_alignment_for_dynamic_mixed_labels(self):
        label_direction = self.method_source("QLabel", "_apply_content_direction")
        self.assertIn('self.property("forcePersianDirection")', label_direction)
        self.assertIn("rtl = is_rtl_text(clean_text) if auto_control_center", label_direction)
        self.assertIn("if alignment & Qt.AlignmentFlag.AlignHCenter and not rtl", label_direction)
        rtl = self.method_source("SettingsDialog", "_apply_control_center_rtl")
        self.assertIn('label.setProperty("forcePersianDirection", rtl)', rtl)
        self.assertIn("Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft", rtl)

    def test_redundant_engine_and_theme_badges_are_removed_from_header(self):
        build = self.method_source("SettingsDialog", "_build")
        style = self.method_source("SettingsDialog", "_apply_theme_style")
        self.assertNotIn("header_engine_badge", build)
        self.assertNotIn("theme_badge", build)
        self.assertNotIn("settingsEngineBadge", style)
        self.assertNotIn("settingsThemeBadge", style)
        self.assertIn("overview_engine_value", self.method_source("SettingsDialog", "_build_overview_page"))
        self.assertIn("overview_theme_value", self.method_source("SettingsDialog", "_build_overview_page"))

    def test_centered_persian_labels_are_overridden_to_right_alignment(self):
        direction = self.method_source("QLabel", "_apply_content_direction")
        self.assertIn("if alignment & Qt.AlignmentFlag.AlignHCenter and not rtl", direction)
        rtl = self.method_source("SettingsDialog", "_apply_control_center_rtl")
        self.assertIn('"captionPreviewPersian"', self.source)
        self.assertIn("alignment = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute", rtl)
        self.assertNotIn('"captionPreviewPersian", "captionPreviewHint"', rtl)

    def test_group_titles_combo_items_and_lists_use_language_aware_alignment(self):
        rtl = self.method_source("SettingsDialog", "_apply_control_center_rtl")
        self.assertIn("group.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)", rtl)
        self.assertIn("Qt.ItemDataRole.TextAlignmentRole", rtl)
        self.assertIn("item.setTextAlignment(", rtl)
        self.assertIn("is_rtl_text(item.text())", rtl)

    def test_persian_buttons_are_right_aligned_and_english_buttons_left_aligned(self):
        rtl = self.method_source("SettingsDialog", "_apply_control_center_rtl")
        style = self.method_source("SettingsDialog", "_apply_theme_style")
        self.assertIn('button.setProperty("controlCenterPersianText", rtl)', rtl)
        self.assertIn('QPushButton[controlCenterPersianText="false"] {{ text-align: left; }}', style)

    def test_persian_text_buttons_follow_rtl_but_shortcut_chips_stay_centered(self):
        source = self.method_source("SettingsDialog", "_apply_theme_style")
        self.assertIn("QPushButton {{ text-align: right; }}", source)
        self.assertIn("QPushButton#settingsShortcutKey {{ text-align: center;", source)
        rtl = self.method_source("SettingsDialog", "_apply_control_center_rtl")
        self.assertIn("for button in self.findChildren(QPushButton)", rtl)
        self.assertIn("button.setLayoutDirection(", rtl)


if __name__ == "__main__":
    unittest.main()
