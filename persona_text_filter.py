"""Clean up reply text as it arrives from the LLM, before anything else sees it.

The hub runs every reply through clean_reply() (see llm() in persona_hub.py),
so the chat bubble, the speech, the replayed history and mem0 all get the
same cleaned text:

- curly quotes straightened,
- look-alike spaces and hyphens made plain,
- markdown bold (**word**, __word__) unwrapped, since the bubbles show it raw,
- citation marks like 【1】 or 【1†L8-L11】 removed; the sources stay in the
  saved research files.

This file has no service code, so it can be tested on its own.
"""

import re

from persona_schemas import PLAIN_LOOKALIKES, STRAIGHT_QUOTES


# ─── Characters ───────────────────────────────────────────────────────────────

def straighten_quotes(text: str) -> str:
    """Swap curly quotes and apostrophes for plain ones (see STRAIGHT_QUOTES)."""
    for curly, plain in STRAIGHT_QUOTES:
        text = text.replace(curly, plain)

    return text


def plain_lookalikes(text: str) -> str:
    """Swap look-alike spaces and hyphens for plain ones (see PLAIN_LOOKALIKES)."""
    for fancy, plain in PLAIN_LOOKALIKES:
        text = text.replace(fancy, plain)

    return text


# ─── Markup ───────────────────────────────────────────────────────────────────

# **word** or __word__, on one line; the words inside are kept.
BOLD_STARS       = r"\*\*([^*\n]+)\*\*"
BOLD_UNDERSCORES = r"__([^_\n]+)__"

# A citation mark, and the spaces before it: 【1】, 【source】, 【1†L8-L11】.
CITATION_MARK = r"\s*【[^】]*】"


def remove_bold(text: str) -> str:
    """Unwrap markdown bold, keeping the words: "**12:23 PM**" becomes "12:23 PM"."""
    text = re.sub(BOLD_STARS, r"\1", text)
    text = re.sub(BOLD_UNDERSCORES, r"\1", text)
    return text


def remove_citation_marks(text: str) -> str:
    """Remove citation marks like 【1】 or 【1†L8-L11】, with the spaces before them."""
    return re.sub(CITATION_MARK, "", text)


def trim_blank_edges(text: str) -> str:
    """
    Remove blank lines and spaces at the start and end. Reasoning models
    (Qwen, for one) begin the answer with the blank lines left after their
    hidden thinking, which a bubble that keeps line breaks would show.
    """
    return text.strip()


# ─── The Whole Filter ─────────────────────────────────────────────────────────

def clean_reply(text: str) -> str:
    """Every cleanup above, in order. The hub calls this on each reply."""
    text = straighten_quotes(text)
    text = plain_lookalikes(text)
    text = remove_bold(text)
    text = remove_citation_marks(text)
    text = trim_blank_edges(text)
    return text
