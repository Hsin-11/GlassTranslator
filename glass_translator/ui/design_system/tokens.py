"""Central design tokens for the GlassTranslator Liquid Glass system.

The palette remains user-selectable in ``config.THEMES``.  This module owns
shared geometry, typography, motion and control dimensions so the Qt views can
share one visual language without duplicating interaction constants.
"""

# Motion is deliberately short and interruptible.  The timings are suitable
# for a desktop control center and avoid the slower, staged transitions used
# by the previous cinematic profile.
SIGNATURE_MOTION = {
    "hover": 145,
    "press": 105,
    "toggle": 160,
    "navigation": 175,
    "page_transition": 190,
    "card_entrance": 180,
    "theme_transition": 200,
    "control_center_entrance": 190,
    "preview_update": 120,
}

# Alpha values are intentionally high enough to keep text readable over busy
# desktop/game backgrounds while allowing a restrained glass material to show.
SIGNATURE_SURFACES = {
    "glass_alpha_dark": 226,
    "glass_alpha_aurora": 224,
    "glass_alpha_light": 240,
    "ambient_alpha_dark": 12,
    "ambient_alpha_aurora": 22,
    "ambient_alpha_light": 7,
}

# Point sizes are used for Qt fonts/QSS. 9pt remains the smallest visible text.
TYPOGRAPHY = {
    "hero": 18,
    "page_title": 15,
    "section_title": 12,
    "body": 10.5,
    "body_compact": 9.5,
    "caption": 9,
    "metadata": 9,
    "minimum_metadata": 9,
}

SPACING = {
    "page_x": 18,
    "page_y": 16,
    "section_gap": 16,
    "card_gap": 12,
    "control_gap": 9,
    "compact_gap": 6,
}

RADIUS = {
    "window": 24,
    "panel": 20,
    "card": 16,
    "control": 12,
    "chip": 9,
    "pill": 999,
}

CONTROL = {
    "slider_track": 5,
    "slider_thumb": 16,
    "switch_width": 44,
    "switch_height": 24,
    "switch_thumb": 18,
    "icon_button": 40,
    "button_min_height": 36,
    "input_min_height": 34,
}

LAYOUT = {
    "navigation_wide": 196,
    "navigation_compact": 164,
    "compact_window_width": 1040,
    "single_column_width": 900,
    "history_stacked_width": 700,
}
