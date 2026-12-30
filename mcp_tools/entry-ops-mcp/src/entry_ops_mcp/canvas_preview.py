"""Admin-settable Canvas preview mode. Invalid values fail safe to on_request."""

from __future__ import annotations

import os

ALLOWED_CANVAS_PREVIEW_MODES = ("on_request", "every_revision", "off")


def get_canvas_preview_mode() -> str:
    value = os.getenv("CANVAS_PREVIEW_MODE", "on_request").strip().lower()
    if value in ALLOWED_CANVAS_PREVIEW_MODES:
        return value
    return "on_request"
