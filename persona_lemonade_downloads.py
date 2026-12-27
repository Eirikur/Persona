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

import re
import time

import httpx

from persona_schemas import LEMONADE_URL


# ─── Configuration ────────────────────────────────────────────────────────────

SOURCES          = ("huggingface", "modelscope")
SEARCH_LIMIT     = 50     # Lemonade's own maximum
SEARCH_MIN_CHARS = 3      # Lemonade refuses shorter searches
SEARCH_TIMEOUT   = 30.0   # seconds; the registries can be slow
QUICK_TIMEOUT    = 10.0   # seconds, for questions Lemonade answers itself
CANCEL_WAIT      = 15     # seconds to wait for a cancelled download to stop

# Hugging Face's own model search, asked only for what Lemonade's search
# leaves out: each model's parameter count and context length.
HF_MODELS_URL = "https://huggingface.co/api/models"

# A model's size as its name gives it: "35B" in Qwen4-35B-A3B, "0.6B" in
# Qwen3-0.6B, "120b" in gpt-oss-120b, "256M" in SmolVLM-256M. Not "3B" in
# "A3B" or "4B" in "E4B": the number must not follow a letter or digit.
NAME_SIZE_PATTERN = r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)([BbMm])(?![A-Za-z0-9])"

NAME_SIZE_UNITS = {
    "b": 1_000_000_000,
    "m": 1_000_000,
}

# Hugging Face reads one GGUF file per repository, sometimes the small
# vision helper (mmproj); a count below this is that, not the model.
SMALLEST_BELIEVABLE_MODEL = 500_000_000

# Names Persona registers its downloads under, e.g.
# user.unsloth-Qwen3-0.6B-GGUF-Q4_K_M. "user." keeps them apart from
# Lemonade's built-in models; the repository's owner keeps two owners'
# copies of a model apart; the variant keeps two quantizations apart.
# Lemonade's model list shows them without the "user." part.
MODEL_NAME_PREFIX = "user."

# Labels that promise a draft model; dropped when a variant has none.
DRAFT_LABELS = ("mtp", "dflash")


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

    answer = ask_lemonade("GET", "/registry/search", SEARCH_TIMEOUT, params=params)

    if source == "huggingface":
        add_gguf_facts(query, answer["results"])

    # The size in the name beats Hugging Face's count, which can be a
    # side file's (see add_gguf_facts).
    for result in answer["results"]:
        from_name = params_from_name(result["repository_id"])
        if from_name:
            result["params"] = from_name

    return answer


def params_from_name(repository_id: str) -> int:
    """The parameter count a model's name states, e.g. 35000000000 for Qwen4-35B-A3B; 0 if it states none."""
    found = re.search(NAME_SIZE_PATTERN, repository_id.split("/")[-1])
    if found is None:
        return 0

    return int(float(found.group(1)) * NAME_SIZE_UNITS[found.group(2).lower()])


def add_gguf_facts(query: str, results: list[dict]) -> None:
    """
    Add each result's parameter count ("params") and context length
    ("context_length") where Hugging Face knows them, read from the
    model's GGUF files. Hugging Face reads one file per repository, so its
    count can be a side file's: search() prefers the size in the name. Lemonade's search doesn't pass these on, so this
    asks Hugging Face's own model search the same question once, sending
    only the search text. If it doesn't answer, the results simply go
    without.
    """
    params = {
        "search":   query,
        "filter":   "gguf",
        "sort":     "downloads",
        "limit":    SEARCH_LIMIT,
        "expand[]": "gguf",
    }

    try:
        answer = httpx.get(HF_MODELS_URL, params=params, timeout=SEARCH_TIMEOUT)
        models = answer.json()
    except (httpx.HTTPError, ValueError):
        return

    if not isinstance(models, list):
        return

    facts = {}
    for model in models:
        gguf = model.get("gguf")
        if isinstance(gguf, dict):
            facts[model.get("id", "").lower()] = gguf

    for result in results:
        gguf = facts.get(result["repository_id"].lower())
        if gguf is None:
            continue
        if gguf.get("total", 0) >= SMALLEST_BELIEVABLE_MODEL:
            result["params"] = gguf["total"]
        if gguf.get("context_length"):
            result["context_length"] = gguf["context_length"]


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


def downloaded_checkpoints() -> list[str]:
    """
    The main checkpoint of every model Lemonade has downloaded, such as
    "unsloth/gemma-4-12b-it-GGUF:Q4_K_M" or "ggml-org/gpt-oss-120b-GGUF:gpt-oss-120b-MXFP4.gguf"
    (a variant name or a file name after the colon). The page uses these
    to tick what's already here, by file rather than by model name.
    """
    answer = ask_lemonade("GET", "/models", QUICK_TIMEOUT)

    checkpoints = []
    for model in answer["data"]:
        if model.get("downloaded") and model.get("checkpoint"):
            checkpoints.append(model["checkpoint"])

    return checkpoints


def free_bytes() -> int:
    """How many bytes are free on the disk Lemonade keeps its models on."""
    info = ask_lemonade("GET", "/system-info", QUICK_TIMEOUT)

    return info["model_storage"]["free_bytes"]


# ─── Downloading ──────────────────────────────────────────────────────────────

def model_name_for(checkpoint: str, variant: str) -> str:
    """The name Persona registers a download under, e.g. user.unsloth-Qwen3-0.6B-GGUF-Q4_K_M."""
    owner, repository = checkpoint.split("/", 1)

    return MODEL_NAME_PREFIX + owner + "-" + repository + "-" + variant


def model_info(model_name: str) -> dict | None:
    """What Lemonade knows about one model (checkpoint, source, "downloaded"), or None if it has no such model."""
    try:
        answer = httpx.get(LEMONADE_URL + "/models/" + model_name, timeout=QUICK_TIMEOUT)
    except httpx.HTTPError as problem:
        raise LemonadeError("Lemonade isn't answering: " + str(problem))

    if answer.status_code == 404:
        return None

    if answer.status_code >= 400:
        raise LemonadeError("Lemonade said " + str(answer.status_code) + ": " + answer.text[:400])

    return answer.json()


def download_request(checkpoint: str, source: str, variant: str) -> dict:
    """
    Build the request Lemonade needs to register and download one variant:
    its main file, plus the vision file (mmproj) and the draft model when
    the repository has them, laid out the way Lemonade's own built-in
    models are ("repository:file" by role).
    """
    details = variants(checkpoint, source)

    chosen = None
    for choice in details["variants"]:
        if choice["name"] == variant:
            chosen = choice

    if chosen is None:
        raise LemonadeError(checkpoint + " has no variant " + variant)

    checkpoints = {"main": checkpoint + ":" + variant}

    if details["mmproj_files"]:
        checkpoints["mmproj"] = checkpoint + ":" + details["mmproj_files"][0]

    labels = []
    for label in details["suggested_labels"]:
        labels.append(label)

    if chosen.get("draft_file"):
        checkpoints["draft"] = checkpoint + ":" + chosen["draft_file"]
    else:
        for label in DRAFT_LABELS:
            if label in labels:
                labels.remove(label)

    return {
        "model_name":  model_name_for(checkpoint, variant),
        "checkpoints": checkpoints,
        "recipe":      details["recipe"],
        "source":      source,
        "labels":      labels,

        # The server owns the download: it answers at once and keeps going
        # after this request ends. (With subscribe true, the default,
        # closing the connection would cancel it.)
        "stream":      True,
        "subscribe":   False,
    }


def start_download(checkpoint: str, source: str, variant: str) -> dict:
    """
    Start a server-owned download of one variant of a repository, and
    answer Lemonade's first snapshot of the download job.

    Refuses when the name is already taken by a different model, so a
    download never re-points a model Lemonade already has.
    """
    body = download_request(checkpoint, source, variant)

    existing = model_info(body["model_name"])
    if existing is not None:
        same_files  = existing.get("checkpoints", {}).get("main") == body["checkpoints"]["main"]
        same_source = existing.get("registry_source") == source

        if not (same_files and same_source):
            raise LemonadeError(body["model_name"] + " is already a different model, from "
                                + str(existing.get("checkpoint")) + " on "
                                + str(existing.get("registry_source")))

    return ask_lemonade("POST", "/pull", QUICK_TIMEOUT, body=body)


def resume(model_name: str) -> dict:
    """
    Carry on with a paused (or failed) download. Lemonade picks up from
    the partial file, and needs only the name it registered the model
    under, so this works after the page reloads.
    """
    body = {
        "model_name": model_name,
        "stream":     True,
        "subscribe":  False,
    }

    return ask_lemonade("POST", "/pull", QUICK_TIMEOUT, body=body)


def downloads() -> list[dict]:
    """Every download job Lemonade is keeping: running, paused, cancelled, failed, or finished in the last 30 seconds."""
    return ask_lemonade("GET", "/downloads", QUICK_TIMEOUT)


def find_job(job_id: str) -> dict | None:
    """One download job from Lemonade's list, by its id, or None if it isn't listed."""
    for job in downloads():
        if job["id"] == job_id:
            return job

    return None


def pause(job_id: str) -> dict:
    """Pause one download; resume() carries on from where it stopped."""
    body = {
        "id":     job_id,
        "action": "pause",
    }

    return ask_lemonade("POST", "/downloads/control", QUICK_TIMEOUT, body=body)


def remove(job_id: str) -> dict:
    """Take a stopped job (finished, cancelled or failed) off Lemonade's list."""
    body = {
        "id":     job_id,
        "action": "remove",
    }

    return ask_lemonade("POST", "/downloads/control", QUICK_TIMEOUT, body=body)


def cancel(job_id: str) -> dict:
    """
    Cancel one download and clean up after it.

    Lemonade's cancel leaves the partial file on disk, so this waits for
    the download to stop, takes the job off the list, and then asks
    Lemonade to delete the model, which removes the partial file and the
    model's entry. The delete is skipped when the model was already fully
    downloaded (an update was cancelled), so the good copy stays.
    """
    job = find_job(job_id)
    if job is None:
        raise LemonadeError("No download " + job_id)

    model_name = job["model_name"]
    before     = model_info(model_name)

    body = {
        "id":     job_id,
        "action": "cancel",
    }
    ask_lemonade("POST", "/downloads/control", QUICK_TIMEOUT, body=body)

    # Wait for the download to stop before touching its files.
    waited = 0.0
    while waited < CANCEL_WAIT:
        job = find_job(job_id)
        if job is None or not job["running"]:
            break
        time.sleep(0.5)
        waited = waited + 0.5

    if job is not None and job["running"]:
        raise LemonadeError(model_name + " didn't stop within " + str(CANCEL_WAIT) + " seconds")

    remove(job_id)

    if before is not None and before.get("downloaded"):
        return {"status": "cancelled", "model_name": model_name, "deleted": False}

    ask_lemonade("POST", "/delete", QUICK_TIMEOUT, body={"model_name": model_name})

    return {"status": "cancelled", "model_name": model_name, "deleted": True}


# ─── Watching ─────────────────────────────────────────────────────────────────

# The hub asks Lemonade this often whether a download has finished, so it
# can tell the owner even with the Models window closed. Lemonade lists a
# finished download for only 30 seconds, so this must be well under that.
WATCH_SECONDS = 5

ACTIVE_STATES = ("downloading", "paused")


def news(seen: dict, jobs: list[dict], first_look: bool = False) -> list[dict]:
    """
    Compare Lemonade's download list with what was seen last time, and
    answer what happened since: one {"what", "model_name", "error"} for
    each download that finished ("finished") or failed ("failed").

    seen is kept between calls, by job id: {"status", "model_name"}, with
    status "told" once a download's end has been reported, so a finished
    download still listed for its 30 seconds isn't reported again.
    A cancelled download is not news: the owner cancelled it.

    A download tried again after it failed is followed afresh, so its
    finish is news too. On the first_look after the hub starts, failed
    downloads Lemonade is still keeping are marked told without being
    reported: they were reported before the restart.
    """
    happened = []
    listed   = []

    for job in jobs:
        job_id = job["id"]
        status = job["status"]
        listed.append(job_id)

        # Going (again, perhaps, after Try again): follow it.
        if status in ACTIVE_STATES:
            seen[job_id] = {"status": status, "model_name": job["model_name"]}
            continue

        if seen.get(job_id, {}).get("status") == "told":
            continue

        if status == "error" and first_look:
            seen[job_id] = {"status": "told", "model_name": job["model_name"]}
            continue

        if status == "completed":
            happened.append({"what": "finished", "model_name": job["model_name"], "error": ""})
        elif status == "error":
            happened.append({"what": "failed", "model_name": job["model_name"],
                             "error": job.get("error", "")})

        seen[job_id] = {"status": "told", "model_name": job["model_name"]}

    # A download that was going last time and isn't listed at all now
    # finished, or was removed, between two looks: ask Lemonade which.
    for job_id in list(seen.keys()):
        if job_id in listed:
            continue

        was = seen.pop(job_id)
        if was["status"] not in ACTIVE_STATES:
            continue

        info = model_info(was["model_name"])
        if info is not None and info.get("downloaded"):
            happened.append({"what": "finished", "model_name": was["model_name"], "error": ""})

    return happened


def listed_name(model_name: str) -> str:
    """The name Lemonade's model list (and the Personas picker) shows: without "user."."""
    return model_name.removeprefix(MODEL_NAME_PREFIX)
