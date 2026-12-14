# Glass Translator 0.4.28 — Control Center Brand Icon

- Replaced the textual `GT` badge in the Control Center header with `assets/glass_translator.ico`.
- Resolve the icon from the project assets directory in source runs and from the PyInstaller bundle root in packaged builds.
- Keep a PNG fallback for custom source layouts where the ICO is missing, and a text fallback only if neither image can be loaded.
- Preserve the existing 46×46 brand slot, header layout, and light/dark theme behavior.
- Added a regression test confirming the ICO asset is present and used by the header.

The ICO is already included by the PyInstaller spec and Windows installer configuration through the existing `assets` folder.
