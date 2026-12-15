# Glass Translator

## Version 0.4.30

- Replaced the Control Center `GT` text mark with the existing `assets/glass_translator.ico` application icon.
- Added source and PyInstaller resource-path resolution with PNG/text fallbacks.

- Rebuilt the settings window as a control hub with an overview dashboard and quick navigation.
- Replaced the long translation-engine form with six engine cards and a focused settings page for each engine.
- Moved less-frequently used OCR scheduling, CPU-thread, and diagnostic controls into a dedicated Advanced page.
- Added overview cards for the active engine, OCR profile, theme, and primary shortcuts.
- Added theme-aware engine cards, active-engine states, and dashboard icon recoloring.
- Preserved existing settings keys, save behavior, engine test signals, model-download signals, and application package paths.

A Windows 10/11 desktop subtitle translator built with Python and PySide6. It captures a selected screen or game region, recognizes text, translates recognized dialogue, and displays the result in a floating caption panel or as an in-place overlay.

**Current version:** `0.4.30`. The Windows release is built as a validated PyInstaller onedir package; model weights remain separate downloads.

## Features

- Select a screen/game region and optionally follow the target window.
- Capture, PaddleOCR recognition, subtitle stabilization, and a FIFO translation queue.
- A separate FIFO presentation queue gives each translation a configurable minimum dwell time (1–10 seconds). If no next translation is ready, the last caption remains visible until the next completed translation arrives.
- Floating translation panel and optional in-place subtitle replacement.
- Online translation, Google Cloud, LM Studio, Marian NMT, and NLLB-200 Fast / Quality.
- History, glossary, and light/dark themes with the Aurora Glass visual identity.
- Live subtitle-style preview and a redesigned control hub with an overview dashboard, dedicated engine settings pages, and a separate Advanced section.

## Quick start

1. Install Python 3.11 x64 on Windows.
2. Clone this repository.
3. Run `scripts\setup_windows.bat`.
4. Run `scripts\run_windows.bat`.

```powershell
git clone YOUR_PUBLIC_REPOSITORY_URL
cd GlassTranslator
scripts\setup_windows.bat
scripts\run_windows.bat
```

See [the Persian guide](docs/README_FA.md) and [quick-start guide](docs/START_HERE_FA.md) for additional setup details.

## Windows executable release

Build on Windows 10/11 x64 with CPython 3.11 x64 using the single entry point:

```bat
packaging\build_windows.bat
```

The pipeline installs and verifies required runtimes, runs tests, builds a GUI executable plus a separate console-subsystem NLLB worker in one onedir package, validates both frozen entry points, then creates a versioned ZIP, SHA-256, file manifest, and exact dependency lock. Keep `GlassTranslator.exe`, `GlassTranslatorNLLBWorker.exe`, and `_internal` together. See [the build guide](docs/README_BUILD_EXE_FA.md).

## NLLB model notice

Model weights are not stored in this repository. Users download them separately. The NLLB-200 weights referenced by this project are licensed under **CC-BY-NC-4.0** and are for non-commercial use only. See [Third-party notices](docs/THIRD_PARTY_NOTICES.md).

## Repository layout

The executable Python package remains at `glass_translator/` because Python imports, the isolated NLLB worker, Windows scripts, and PyInstaller packaging depend on the existing package path. Documentation and GitHub-specific files are organized separately without moving runtime modules.

## Tests

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
python -m compileall -q .
```

Passing unit tests do not replace end-to-end testing of OCR, games, NLLB inference, or the PySide6 interface on Windows.

## Project license

A separate license for the Glass Translator source code has not yet been selected. A public GitHub repository does not, by itself, grant permission to reuse, modify, or redistribute the project. Third-party components and model weights retain their own licenses.

### OCR profiles in 0.4.17

Version 0.4.17 aligns CPU thread limits across Paddle, OpenMP, MKL and OpenBLAS, and applies profile-based maximum detector input sizes for Fast/Balanced/Accurate modes. Actual OCR latency still depends on CPU hardware, selected region size, and text size; verify it in the live diagnostics.

### Separate translation presentation queue in 0.4.17

Each completed dialogue is added to a presentation FIFO. New OCR captions and source-caption clearing no longer erase a previously completed translation. Each queued result carries its own source geometry and is presented in order. The dwell time is configurable from 1 to 10 seconds (2 seconds by default). Screen images are never sent to the translation engine; only recognized, deduplicated text is translated.

### Aurora Glass visual refinement in 0.4.17

The light and dark palettes now use a consistent semantic color system for surfaces, controls, focus, hover, pressed, success, warning and error states. Settings checkboxes render as compact toggle switches; primary and icon buttons, menus, inputs, lists, sliders and progress bars share the same visual language. The in-place Persian caption is horizontally and vertically centered while remaining anchored to the detected source subtitle geometry.

### Reading hold and bilingual text alignment in 0.4.19

When “Keep last translation after stop” is enabled, pressing Stop freezes the last completed caption, independent of whether the overlay was temporarily hidden for capture safety. After OCR resumes, the caption remains until the next successful translation; then the presentation FIFO continues in arrival order. If the display queue is empty when a caption reaches the end of its minimum dwell time, that caption remains visible until another result arrives.

Persian-dominant labels and log entries align right; English-dominant entries align left. History keeps the source text at left and the Persian translation at right. Search inputs and the LM Studio system prompt adapt their direction to the text being typed.


## Version 0.4.29
- Corrected the Control Center physical RTL order: brand mark and navigation rail are on the right.
- Reduced capture-producer overhead on low-core CPUs using adaptive sampling. OCR inference latency still depends on hardware and inference backend.
- See `docs/releases/RELEASE_NOTES_v0.4.27.md`.
