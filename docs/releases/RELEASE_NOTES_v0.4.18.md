# Glass Translator 0.4.18 — Reading hold and bilingual text direction

## Caption display behavior

- The configured 1–10 second duration is a **minimum dwell time** for each completed caption.
- When the display FIFO is empty at the end of that minimum duration, the last completed caption remains visible until another completed translation arrives.
- The optional reading-hold preference freezes the current completed caption and its timer when OCR is stopped with F11.
- On resume with F10, the frozen caption remains until a successful new translation arrives; completed display items continue in FIFO order.
- Hold validity is based on the completed display item, not on temporary QWidget visibility caused by capture-safety rules.
- When MSS cannot exclude the overlay from capture, the in-place overlay may be hidden while OCR is active to prevent translating its own Persian output. After OCR stops, the held caption can be shown again.

## Bilingual UI alignment

- Persian-dominant labels, input text and log entries are right-aligned / RTL.
- English-dominant content is left-aligned / LTR.
- History preserves English source on the left and Persian translation on the right.
- Each log entry receives its own text direction instead of inheriting one global direction.

## Settings clarity

- The reading-hold checkbox now explicitly says it applies when Stop (F11) is pressed.
- Its help text clarifies that enabling the checkbox does not itself pause OCR.

## Validation

- 162 unit and source-contract tests passed.
- Python compile check passed.
- PySide6 runtime / visual verification and end-to-end Windows capture tests were not available in the build environment.
