"""Persona Models window — every provider's models, with this startup's changes.

When the startup provider check finds more new models than System names
out loud ("... and 30 more"), this window opens beside the chat window.
It shows each provider's full model list: new models in bold, models that
have gone struck through, in their old places.

The page (persona_models.html) reads the hub's GET /models/changes, which
holds only this startup's comparison: gone models are not saved anywhere,
so after a restart they are simply not there.
"""

from persona_side_window import show_window as show_side_window


# ─── Configuration ────────────────────────────────────────────────────────────

MODELS_WINDOW_TITLE = "Persona Models"   # must match <title> in persona_models.html
MODELS_WINDOW_WIDTH = 900
MODELS_WINDOW_URL   = "http://localhost:8400/ui/persona_models.html"


# ─── Showing the Window ───────────────────────────────────────────────────────

def show_window(chat_title: str) -> None:
    """Bring the Models window to the front, opening it beside the chat window first if it isn't open."""
    show_side_window(MODELS_WINDOW_TITLE, MODELS_WINDOW_URL, MODELS_WINDOW_WIDTH, chat_title)
