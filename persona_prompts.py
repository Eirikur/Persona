"""
Persona prompts: where each persona's system prompt comes from.

A persona's prompt is the file personas/<folder>/prompt.md when it has
one, <folder> being its display name in lower case (Sal's is "sal").
Without a file, the system_prompt in state.json is used, as before, so
personas can move over to files one at a time.

The file is read on every reply, so a saved edit is used by the next one,
with no restart.

The text built here is never stored on the persona. save() writes the
whole persona into state.json, and the file's text must not end up there.
"""

from pathlib import Path

from persona_schemas import PERSONAS_DIR, PROMPT_FILE_NAME, Persona


# ─── Prompt Files ─────────────────────────────────────────────────────────────

def prompt_file(folder: str) -> Path:
    """Where the prompt file for this persona folder is (it may not exist)."""
    return PERSONAS_DIR / folder / PROMPT_FILE_NAME


def base_prompt(persona: Persona, folder: str) -> tuple[str, list[str]]:
    """
    The persona's system prompt before the hub adds memories and overheard
    exchanges, plus a list of problems worth reporting (empty when all is
    well). folder is the persona's display name in lower case.

    No file: state.json's text, no problem. A file that can't be read, or
    is empty: state.json's text, and a problem saying so.
    """
    problems = []
    path     = prompt_file(folder)

    if not path.exists():
        return persona.system_prompt, problems

    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError as error:
        problems.append("can't read " + str(path) + " (" + str(error) + "), using state.json's prompt")
        return persona.system_prompt, problems

    if not text:
        problems.append(str(path) + " is empty, using state.json's prompt")
        return persona.system_prompt, problems

    return text, problems
