"""Lemonade model downloads — search, choose a variant, download.

Lemonade (the local model server, lemond.service) can search Hugging Face
and ModelScope, list the variants (quantizations) of a model repository,
and download one. Persona only asks; the Lemonade server does the
downloading. A download is started as "server-owned", so it keeps going
when the request ends, when the browser closes, and when Persona stops:
stopping persona.target leaves lemond running.

The hub's /lemonade/... routes call these functions, and the Persona
Models window's "Get models" view calls those routes.

Lemonade's API is documented in
/usr/share/lemonade-server/resources/docs/api/lemonade.md
"""

import httpx

from persona_schemas import LEMONADE_URL


# ─── Configuration ────────────────────────────────────────────────────────────

SOURCES          = ("huggingface", "modelscope")
SEARCH_LIMIT     = 50     # Lemonade's own maximum
SEARCH_MIN_CHARS = 3      # Lemonade refuses shorter searches
SEARCH_TIMEOUT   = 30.0   # seconds; the registries can be slow
QUICK_TIMEOUT    = 10.0   # seconds, for questions Lemonade answers itself
CONTROL_ACTIONS  = ("pause", "cancel", "remove")

# Names Lemonade gives models Persona downloads: "user." keeps them apart
# from Lemonade's built-in models, and the variant on the end keeps two
# quantizations of one repository apart.
MODEL_NAME_PREFIX = "user."


# ─── Errors ───────────────────────────────────────────────────────────────────

class LemonadeError(Exception):
    """Lemonade couldn't be reached, or answered with an error; the message says which, in plain words."""


def ask_lemonade(method: str, path: str, timeout: float, params: dict | None = None,
                 body: dict | None = None):
    """
    Send one request to Lemonade and return its JSON answer.

    Raises LemonadeError with Lemonade's own explanation when it answers
    with an error, so the page can show why (a bad name, a rate limit).
    """
    url = LEMONADE_URL + path

    try:
        answer = httpx.request(method, url, params=params, json=body, timeout=timeout)
    except httpx.TimeoutException:
        raise LemonadeError("Lemonade didn't answer in " + str(int(timeout)) + " seconds")
    except httpx.HTTPError as problem:
        raise LemonadeError("Lemonade isn't answering: " + str(problem))

    if answer.status_code >= 400:
        raise LemonadeError("Lemonade said " + str(answer.status_code) + ": " + answer.text[:400])

    return answer.json()


# ─── Searching ────────────────────────────────────────────────────────────────

def search(query: str, source: str) -> dict:
    """
    Search Hugging Face or ModelScope for GGUF model repositories.

    Answers Lemonade's own search result: "results" holds up to
    SEARCH_LIMIT repositories, most downloaded first. A search for "gguf"
    works as a list of the most popular models.
    """
    query = query.strip()

    if len(query) < SEARCH_MIN_CHARS:
        raise LemonadeError("Type at least " + str(SEARCH_MIN_CHARS) + " letters to search")

    if source not in SOURCES:
        raise LemonadeError("Unknown source: " + source)

    params = {
        "query":  query,
        "source": source,
        "format": "gguf",
        "limit":  SEARCH_LIMIT,
    }

    return ask_lemonade("GET", "/registry/search", SEARCH_TIMEOUT, params=params)


def variants(checkpoint: str, source: str) -> dict:
    """
    List the variants of one repository, such as Q4_K_M or Q8_0, with
    each one's size in bytes ("size_bytes"). Lemonade lists the usual
    choices first.
    """
    params = {
        "checkpoint": checkpoint,
        "source":     source,
    }

    return ask_lemonade("GET", "/pull/variants", SEARCH_TIMEOUT, params=params)


def free_bytes() -> int:
    """How many bytes are free on the disk Lemonade keeps its models on."""
    info = ask_lemonade("GET", "/system-info", QUICK_TIMEOUT)

    return info["model_storage"]["free_bytes"]


# ─── Downloading ──────────────────────────────────────────────────────────────

def model_name_for(suggested_name: str, variant: str) -> str:
    """The name Lemonade will list the download under, e.g. user.Qwen3-0.6B-GGUF-Q4_K_M."""
    return MODEL_NAME_PREFIX + suggested_name + "-" + variant


def start_download(checkpoint: str, source: str, variant: str) -> dict:
    """
    Start a server-owned download of one variant of a repository, and
    answer Lemonade's first snapshot of the download job.

    Asks Lemonade for the repository's details first, so the vision file
    (mmproj) comes along when the model has one, and the model gets the
    labels Lemonade suggests.
    """
    details = variants(checkpoint, source)

    known = []
    for choice in details["variants"]:
        known.append(choice["name"])

    if variant not in known:
        raise LemonadeError(checkpoint + " has no variant " + variant)

    body = {
        "model_name": model_name_for(details["suggested_name"], variant),
        "checkpoint": checkpoint + ":" + variant,
        "recipe":     details["recipe"],
        "source":     source,
        "labels":     details["suggested_labels"],

        # The server owns the download: it answers at once and keeps going
        # after this request ends. (With subscribe true, the default,
        # closing the connection would cancel it.)
        "stream":     True,
        "subscribe":  False,
    }

    if details["mmproj_files"]:
        body["mmproj"] = details["mmproj_files"][0]

    return ask_lemonade("POST", "/pull", QUICK_TIMEOUT, body=body)


def downloads() -> list[dict]:
    """Every download job Lemonade is keeping: running, paused, cancelled, failed, or finished in the last 30 seconds."""
    return ask_lemonade("GET", "/downloads", QUICK_TIMEOUT)


def control(job_id: str, action: str) -> dict:
    """Pause, cancel or remove one download job, by its id (e.g. "model:user.Qwen3-0.6B-GGUF-Q4_K_M")."""
    if action not in CONTROL_ACTIONS:
        raise LemonadeError("Unknown download action: " + action)

    body = {
        "id":     job_id,
        "action": action,
    }

    return ask_lemonade("POST", "/downloads/control", QUICK_TIMEOUT, body=body)
