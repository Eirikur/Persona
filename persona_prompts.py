"""
Persona prompts: where each persona's system prompt comes from.

A persona's prompt is the file personas/<folder>/prompt.md when it has
one, <folder> being its display name in lower case (Sal's is "sal").
Without a file, the system_prompt in state.json is used, as before, so
personas can move over to files one at a time.

A persona can be built from a template: its folder then holds a file
named "template" with the template's folder name in it (e.g. "al"). The
persona's own prompt comes first (who it is), then a blank line, then the
template's (what it shares with the others built from it).
One level only: a template's own "template" file is not followed.

After those come the prompts every persona shares: each .md file in
~/.config/persona/shared/ (SHARED_PROMPTS_DIR), in name order, e.g.
shorthand.md for the owner's terse way of speaking.

The files are read on every reply, so a saved edit is used by the next
one, with no restart.

The text built here is never stored on the persona. save() writes the
whole persona into state.json, and the files' text must not end up there.
"""

from datetime import datetime
from pathlib import Path

from persona_schemas import PERSONAS_DIR, PROMPT_FILE_NAME, TEMPLATE_FILE_NAME, SHARED_PROMPTS_DIR, Persona


# ─── Reading Files ────────────────────────────────────────────────────────────

def read_text(path: Path) -> tuple[str, str]:
    """
    Read a small text file and return (text, problem), the text with
    surrounding blank space removed. A missing file gives ("", ""); the
    caller decides whether that matters. A file that can't be read gives
    ("", a sentence saying why).
    """
    if not path.exists():
        return "", ""

    try:
        return path.read_text(encoding="utf-8").strip(), ""
    except OSError as error:
        return "", "can't read " + str(path) + " (" + str(error) + ")"


# ─── The Persona's Own Prompt ─────────────────────────────────────────────────

def own_prompt(persona: Persona, folder: str) -> tuple[str, list[str]]:
    """
    The persona's own prompt and any problems: its prompt.md if it has
    one, else state.json's text. An empty or unreadable file falls back to
    state.json's text, with a problem saying so.
    """
    path          = PERSONAS_DIR / folder / PROMPT_FILE_NAME
    text, problem = read_text(path)

    if problem:
        return persona.system_prompt, [problem + ", using state.json's prompt"]

    if not path.exists():
        return persona.system_prompt, []

    if not text:
        return persona.system_prompt, [str(path) + " is empty, using state.json's prompt"]

    return text, []


# ─── Templates ────────────────────────────────────────────────────────────────

def template_prompt(folder: str) -> tuple[str, list[str]]:
    """
    The prompt of the template this persona is built from, and any
    problems. ("", []) when the persona has no template file. When the
    template is named but its prompt can't be used, the text is "" and a
    problem says why, so the persona answers with its own prompt alone.
    """
    link_path         = PERSONAS_DIR / folder / TEMPLATE_FILE_NAME
    template, problem = read_text(link_path)

    if problem:
        return "", [problem + ", no template used"]

    if not template:
        return "", []

    template = template.lower()
    if template == folder:
        return "", [str(link_path) + " names its own folder, no template used"]

    prompt_path   = PERSONAS_DIR / template / PROMPT_FILE_NAME
    text, problem = read_text(prompt_path)

    if problem:
        return "", [problem + ", no template used"]

    if not text:
        return "", ["template " + template + " has no prompt in " + str(prompt_path) + ", no template used"]

    return text, []


# ─── Prompts Shared by Every Persona ──────────────────────────────────────────

def shared_prompts() -> tuple[str, list[str]]:
    """
    The text of every .md file in SHARED_PROMPTS_DIR, in name order,
    joined with blank lines, plus any problems. No folder, or an empty
    one, gives ("", []).

    Names starting with "." are skipped: Emacs keeps a lock file named
    ".#shorthand.md" while a file is being edited.
    """
    if not SHARED_PROMPTS_DIR.is_dir():
        return "", []

    texts    = []
    problems = []

    for path in sorted(SHARED_PROMPTS_DIR.glob("*.md")):
        if path.name.startswith("."):
            continue

        text, problem = read_text(path)

        if problem:
            problems.append(problem)
        if text:
            texts.append(text)

    return "\n\n".join(texts), problems


# ─── The Whole Prompt ─────────────────────────────────────────────────────────

def base_prompt(persona: Persona, folder: str) -> tuple[str, list[str]]:
    """
    The persona's system prompt before the hub adds memories and overheard
    exchanges, plus a list of problems worth reporting (empty when all is
    well). folder is the persona's display name in lower case.

    The persona's own prompt comes first, so it says who it is before
    anything else. Then, each after a blank line: the template's prompt,
    if any, and the prompts every persona shares, if any.
    """
    own,      own_problems      = own_prompt(persona, folder)
    template, template_problems = template_prompt(folder)
    shared,   shared_problems   = shared_prompts()

    problems = own_problems + template_problems + shared_problems

    parts = [own]

    if template:
        parts.append(template)
    if shared:
        parts.append(shared)

    return "\n\n".join(parts), problems


# ─── The Time ─────────────────────────────────────────────────────────────────

def time_line() -> str:
    """
    One sentence giving the date and time, for the end of a persona's
    prompt, e.g. "The current local time is Sunday, December 6, 2026,
    3:03 PM EST.", followed by a sentence telling the persona to say only
    the part it is asked for. It starts with a blank line, so it can be
    added straight onto the end of a prompt.

    Written to be read aloud, to the minute. The weekday is spelled out
    because models are poor at working it out from a date.
    """
    now = datetime.now().astimezone()

    hour = now.hour % 12
    if hour == 0:
        hour = 12

    weekday = now.strftime("%A")
    month   = now.strftime("%B")
    am_pm   = now.strftime("%p")
    zone    = now.strftime("%Z")

    date_part = f"{weekday}, {month} {now.day}, {now.year}"
    time_part = f"{hour}:{now.minute:02d} {am_pm} {zone}"

    told_how = "Say only the part you are asked for, the way a person would."

    return ("\n\nThe current local time is " + date_part + ", " + time_part + ". "
            + told_how)
