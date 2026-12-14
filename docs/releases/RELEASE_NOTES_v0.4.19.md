# Glass Translator 0.4.19 — Complete RTL control center and status log

## Persian-first control center

- Applies right-to-left direction to the complete settings/control-center shell.
- Forces QFormLayout captions to the right edge and horizontal rows to Persian reading order.
- Applies content-aware direction to Qt-generated labels that do not use the custom language-aware QLabel class.
- Keeps Latin-only identifiers, English preview copy, and explicitly locked URL fields left-to-right or centered as appropriate.

## Status log internal text

- Sets the QPlainTextEdit document's default QTextOption to RTL and right-aligned, not only the outer editor widget.
- Keeps per-entry direction overrides: Persian-dominant diagnostic messages are right-aligned; English-dominant diagnostics remain left-aligned.
- Sets the initial empty paragraph and future appended blocks to a Persian-first default.

## Validation

- Added source-contract tests for the control-center RTL pass and internal status-log QTextDocument alignment.
- GUI runtime / visual checks still require Windows with the project's PySide6 environment.
