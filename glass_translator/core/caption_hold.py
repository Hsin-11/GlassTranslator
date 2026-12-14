from __future__ import annotations


class CaptionHoldState:
    """Keep the last completed caption frozen while capture is stopped.

    The state is based on the existence of a completed display item, not on
    QWidget visibility: capture-safety rules may temporarily hide the overlay.
    The hold is consumed by the first successful translation received after
    capture resumes, after which the completed-display FIFO continues in order.
    """

    def __init__(self) -> None:
        self.held = False

    def pause_on_stop(self, enabled: bool, has_current_caption: bool) -> bool:
        self.held = bool(enabled and has_current_caption)
        return self.held

    def consume_for_new_translation(self) -> bool:
        was_held = self.held
        self.held = False
        return was_held

    def reset(self) -> None:
        self.held = False
