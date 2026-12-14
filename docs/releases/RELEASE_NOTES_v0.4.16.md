# Glass Translator 0.4.17 — Reading hold and theme interaction polish

## Added
- Optional hold-last-caption behavior when OCR capture is stopped. The visible translated caption remains frozen until the first successful fresh translation after capture resumes.
- Appearance setting: “نگه‌داشتن آخرین ترجمه پس از توقف” (enabled by default).

## Improved
- Engine selector has a clearer selected-state surface, hover feedback, and explicit popup hover/selected colors in both themes.
- Engine badge wording now describes the selected engine rather than implying the selection has already been saved.
- Floating-toolbar button surfaces are derived from the active theme panel color instead of a fixed white translucent fill.
- Switching themes from the floating toolbar now synchronizes an open Settings dialog's theme selector as well as its palette.

## Compatibility
- Existing settings migrate automatically; the new setting defaults to enabled.
- Translation FIFO behavior and OCR scheduling are unchanged.
