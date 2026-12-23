"""Persona model lists — what each provider says it offers.

At startup the hub asks the LLM service for every provider's model list.
That proves each provider's URL works, and the list is kept here, one JSON
file per provider in MODEL_LIST_DIR. Comparing a fresh list with the kept
one tells us which models are new since last time.

A list is only saved after a successful fetch, so a provider that is down
never wipes its kept list (which would make every model look new later).
"""

import json
from pathlib import Path

from persona_schemas import MODEL_LIST_DIR


# ─── Configuration ────────────────────────────────────────────────────────────

MAX_SPOKEN_MODELS = 3   # more new models than this: only the count, list in the Models window

# A fresh list shorter than this share of the kept one is taken for a
# glitch at the provider, not for that many models leaving at once. Only
# for long kept lists: from a short one (Lemonade's 3 local models), the
# owner may really delete most.
MIN_LIST_SHARE      = 0.5
SHARE_RULE_FROM     = 20   # kept lists at least this long get the share rule


# ─── Load & Save ──────────────────────────────────────────────────────────────

def list_file(provider: str) -> Path:
    """The file holding one provider's kept model list."""
    return MODEL_LIST_DIR / (provider + ".json")


def load_list(provider: str) -> list[str] | None:
    """The kept model list for this provider, or None if there isn't one yet."""
    path = list_file(provider)

    if not path.exists():
        return None

    return json.loads(path.read_text())


def save_list(provider: str, models: list[str]) -> None:
    """Keep this provider's model list, sorted, replacing the old one."""
    MODEL_LIST_DIR.mkdir(parents=True, exist_ok=True)
    list_file(provider).write_text(json.dumps(sorted(models), indent=2))


# ─── Comparing ────────────────────────────────────────────────────────────────

def new_models(kept: list[str], current: list[str]) -> list[str]:
    """Models in the current list that the kept list doesn't have, sorted."""
    return sorted(set(current) - set(kept))


def gone_models(kept: list[str], current: list[str]) -> list[str]:
    """Models in the kept list that the current list no longer has, sorted."""
    return sorted(set(kept) - set(current))


def model_variant(model: str) -> str:
    """
    The variant part of an OpenRouter-style name, after the last ":"
    ("batch" for "mistralai/codestral-2508:batch"); "" if there is none.
    """
    if ":" not in model:
        return ""

    return model.rsplit(":", 1)[1]


def looks_like_glitch(kept: list[str], current: list[str]) -> bool:
    """
    True if a provider's fresh list is empty, or, for a long kept list
    (SHARE_RULE_FROM), much shorter than it (MIN_LIST_SHARE): more likely a
    hiccup on their side than that many models leaving at once. Such a list
    is not kept, and not reported, so a false "your model is gone!" never
    teaches the owner to ignore alarms.
    """
    if len(current) == 0:
        return True

    if len(kept) < SHARE_RULE_FROM:
        return False

    return len(current) < len(kept) * MIN_LIST_SHARE


def announcement(provider_name: str, models: list[str]) -> str:
    """
    What System says about new models at one provider, e.g.
    "New model Nancy Drew seen at provider Cerebras."
    Past MAX_SPOKEN_MODELS, only the count: "12 new models at provider
    OpenRouter." The names are in the Models window then.
    """
    if len(models) == 1:
        return "New model " + models[0] + " seen at provider " + provider_name + "."

    if len(models) > MAX_SPOKEN_MODELS:
        return str(len(models)) + " new models at provider " + provider_name + "."

    return "New models " + ", ".join(models) + " seen at provider " + provider_name + "."


def announcement_lines(provider_name: str, models: list[str]) -> str:
    """
    The bubble's version of announcement(): a heading line, then one model
    per line, easier to read than one long sentence. Past
    MAX_SPOKEN_MODELS, just the count, as announcement() says it.
    """
    if len(models) > MAX_SPOKEN_MODELS:
        return announcement(provider_name, models)

    if len(models) == 1:
        heading = "New model at provider " + provider_name + ":"
    else:
        heading = "New models at provider " + provider_name + ":"

    lines = [heading]
    for model in models:
        lines.append("• " + model)

    return "\n".join(lines)
