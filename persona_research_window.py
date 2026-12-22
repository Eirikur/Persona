"""Persona research window — a research result in full, with live links.

The chat bubble is for a spoken-size answer. When a persona thinks the
owner will want more, it calls the show_research tool, and its whole
research result (the answer, then the numbered sources) opens in its own
"Research from Sal" window beside the chat window. The links in it open in
the owner's own browser, not in Persona's Chromium.

The hub remembers which file each persona last showed; the page asks for
it when it opens, and again on a "research" notice from the hub. The text
itself comes from the saved file (see persona_research_files.py), so it
costs the persona nothing in its prompt.
"""

import subprocess
from urllib.parse import quote

from persona_side_window import show_window as show_side_window
import persona_research_files


# ─── Configuration ────────────────────────────────────────────────────────────

RESEARCH_WINDOW_PREFIX = "Research from "    # + persona, e.g. "Research from Sal"
RESEARCH_WINDOW_WIDTH  = 1200

# 127.0.0.1, not localhost: Chromium keeps zoom per host name, and
# localhost is zoomed for the chat window (same as the alert window).
RESEARCH_WINDOW_URL = "http://127.0.0.1:8400/ui/persona_research.html?persona="


# ─── What Each Persona Last Showed ────────────────────────────────────────────

# Persona display name -> research file name, e.g. "Sal" -> "2026-12-22-...md"
shown = {}


def choose(persona: str, name: str) -> str:
    """
    Remember which research file this persona is showing: the one named,
    or its newest if no name is given. Returns the file name, or "" if the
    persona has no research to show.
    """
    if not name:
        newest = persona_research_files.recent_research(persona)
        if not newest:
            return ""
        name = newest[0]["name"]

    text = persona_research_files.read_research(name)
    if text.startswith("No research file named"):
        return ""

    shown[persona] = name
    return name


def shown_research(persona: str) -> dict:
    """The research this persona is showing, as {"name", "text"}; both "" if none."""
    name = shown.get(persona, "")
    if not name:
        return {"name": "", "text": ""}

    return {"name": name, "text": persona_research_files.read_research(name)}


# ─── The Window and the Links ─────────────────────────────────────────────────

def window_title(persona: str) -> str:
    """The research window's title for this persona, e.g. "Research from Sal"."""
    return RESEARCH_WINDOW_PREFIX + persona


def show_window(persona: str, chat_title: str) -> None:
    """Bring this persona's research window forward, opening it beside the chat window first if needed."""
    url = RESEARCH_WINDOW_URL + quote(persona)
    show_side_window(window_title(persona), url, RESEARCH_WINDOW_WIDTH, chat_title)


def open_link(url: str) -> bool:
    """
    Open a web address in the owner's own browser, via xdg-open. Only
    http and https addresses are opened. Returns False if refused.
    """
    if not (url.startswith("http://") or url.startswith("https://")):
        return False

    try:
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        print("open_link: xdg-open not found -- skipping")
        return False

    return True
