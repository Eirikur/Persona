"""
Research files: every successful research result, kept as one Markdown
file in RESEARCH_DIR (~/.local/share/persona/research/).

Why files: a result can be thousands of words, too much to replay in every
prompt. So a persona's prompt holds only its newest result in full, and
the older ones as one line each with the file name. The persona reads an
older one with the read_research tool when the owner asks about it.

The files are kept for good. They are the start of an encyclopedia built
from research, so each one says what was asked, when, by whom, how deeply
and from which source.

A file looks like this:

    # Research: what is Richard Gordon's hypothesis?

    - asked:   2026-12-13 21:40
    - persona: Sal
    - depth:   normal
    - source:  Perplexity

    (the answer, then its numbered sources)
"""

import re
import time

from persona_schemas import RESEARCH_DIR, RESEARCH_OLDER_LISTED


# ─── Saving ───────────────────────────────────────────────────────────────────

TITLE_MARK = "# Research: "


def file_name_for(query: str) -> str:
    """
    A file name for a new result: the date and time, then the first few
    words of the question, e.g. 2026-12-13-214012-what-is-richard-gordons.md
    """
    word_pattern = r"[a-z0-9]+"
    words = re.findall(word_pattern, query.lower())
    slug  = "-".join(words[:6]) or "research"

    return time.strftime("%Y-%m-%d-%H%M%S") + "-" + slug + ".md"


def save_research(query: str, depth: str, persona: str, text: str) -> str:
    """Keep one research result as a file. Returns the file's name."""
    RESEARCH_DIR.mkdir(parents=True, exist_ok=True)

    name = file_name_for(query)

    lines = [
        TITLE_MARK + query,
        "",
        "- asked:   " + time.strftime("%Y-%m-%d %H:%M"),
        "- persona: " + persona,
        "- depth:   " + depth,
        "- source:  Perplexity",
        "",
        text,
        "",
    ]
    (RESEARCH_DIR / name).write_text("\n".join(lines), encoding="utf-8")

    return name


# ─── Reading ──────────────────────────────────────────────────────────────────

def read_research(name: str) -> str:
    """
    The whole text of one research file, by its name. Only plain names in
    RESEARCH_DIR are read: a name with a folder in it is refused.
    """
    if "/" in name or "\\" in name or name.startswith("."):
        return "No research file named " + repr(name) + "."

    path = RESEARCH_DIR / name
    if not path.is_file():
        return "No research file named " + repr(name) + "."

    return path.read_text(encoding="utf-8")


def header_value(text: str, field: str) -> str:
    """One field from a file's header list, e.g. "persona" gives "Sal"."""
    start = "- " + field + ":"

    for line in text.splitlines():
        if line.startswith(start):
            return line[len(start):].strip()

    return ""


def recent_research(persona: str) -> list[dict]:
    """
    This persona's research files, newest first, at most the newest one
    plus RESEARCH_OLDER_LISTED. Each is {"name", "query", "asked", "text"}.
    File names start with the date and time, so sorting them sorts by age.
    """
    if not RESEARCH_DIR.is_dir():
        return []

    wanted = 1 + RESEARCH_OLDER_LISTED
    found  = []

    for path in sorted(RESEARCH_DIR.glob("*.md"), reverse=True):
        text = path.read_text(encoding="utf-8")

        if header_value(text, "persona") != persona:
            continue

        first_line = text.splitlines()[0] if text else ""
        query      = first_line.removeprefix(TITLE_MARK)

        found.append({"name": path.name, "query": query,
                      "asked": header_value(text, "asked"), "text": text})

        if len(found) == wanted:
            break

    return found


# ─── Prompt Block ─────────────────────────────────────────────────────────────

def research_block(persona: str) -> str:
    """
    The part of this persona's system prompt about its research: the newest
    result in full, the older ones one line each. "" if it has none.
    """
    results = recent_research(persona)
    if not results:
        return ""

    newest = results[0]
    older  = results[1:]

    lines = [
        "",
        "",
        "Your research results are kept as files. Your newest one is below in full.",
        "For an older one, call the read_research tool with its file name.",
        "",
        "Newest research (file " + newest["name"] + "):",
        newest["text"],
    ]

    if older:
        lines.append("Older research:")
        for result in older:
            lines.append("- " + result["asked"] + ": " + result["query"] + " (file " + result["name"] + ")")

    return "\n".join(lines)
