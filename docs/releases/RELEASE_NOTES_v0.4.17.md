# Glass Translator 0.4.17 — Settings theme, switch interaction and scrolling fix

## Fixes

- Applied the selected light/dark palette to each settings page and its `QScrollArea` viewport, not just the dialog shell.
- Updated viewport palettes when the theme is previewed, so existing pages repaint immediately when switching themes.
- Reworked vertical and horizontal scrollbar tracks, handles, hover, pressed and page areas to use the active semantic theme colors.
- Fixed the custom iOS-style settings switches by making the full painted control and label area a valid mouse hit target. Keyboard focus and Space toggling remain available.
- Made the caption/toolbar opacity slider thumb more compact and added a theme-aware percentage badge.
- Kept the existing settings keys and save behavior unchanged; no translation, OCR, queue or overlay timing logic was altered.

## Verification

- Added source-level regression tests for the custom switch hit area, themed settings-page backgrounds and theme-aware scrollbars.
- Automated unit tests and Python compilation are run as part of this source package build.
- PySide6 is not installed in the build environment, so native Windows widget rendering and pointer interaction still require a Windows smoke test.
