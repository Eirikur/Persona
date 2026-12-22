"""Persona Tools — function-calling registry for personas.

A tool is a name, an OpenAI-style function schema, and a plain Python
function that runs it. A Persona's `tools` list just names entries here;
persona_llm.py looks them up by name and knows nothing else about them.

To add a tool: write a function that takes the call's arguments (a dict)
and returns a string result, write its schema, and add both to TOOLS.
A tool that must know which persona called it (popup, below) also takes
the persona's display name, and its TOOLS entry has "needs_persona": True.

A tool whose source gives structured data (research, below) may instead
return a dict: {"text": what the persona reads, "data": the full structure}.
The persona only ever sees "text"; "data" goes to the data window.
"""

import json
import os
import re
import shutil
import subprocess
from datetime import datetime

import httpx

import persona_research_files
import persona_timers   # only its time wording here; the timers themselves live in the hub

from persona_schemas import (
    NEWS_SOURCES, NEWS_MAX_ITEMS,
    RESEARCH_PRESETS, RESEARCH_TIMEOUTS,
)


# ─── Web Search (Brave) ────────────────────────────────────────────────────────

def web_search(args: dict) -> str:
    """Run a Brave Search query and return the top results as plain text."""
    api_key = os.environ.get("BRAVE_API_KEY")
    if not api_key:
        return "Web search is not configured -- no BRAVE_API_KEY set in .env."

    query = args.get("query", "")
    response = httpx.get(
        "https://api.search.brave.com/res/v1/web/search",
        params  = {"q": query},
        headers = {"Accept": "application/json", "X-Subscription-Token": api_key},
        timeout = 10.0,
    )
    response.raise_for_status()
    results = response.json().get("web", {}).get("results", [])[:5]

    if not results:
        return f"No results found for {query!r}."

    return "\n\n".join(
        f"{r['title']} -- {r['url']}\n{r.get('description', '')}" for r in results
    )


WEB_SEARCH_SCHEMA = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": "Search the web for current information via Brave Search.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "What to search for."},
            },
            "required": ["query"],
        },
    },
}


# ─── News (command-line readers) ───────────────────────────────────────────────

def find_news_program(source: dict) -> str | None:
    """Return the full path of a news program, or None if it is not installed.
    The environment variable named in the source wins over a PATH lookup."""
    from_env = os.environ.get(source["env_var"])
    if from_env and os.path.exists(from_env):
        return from_env
    return shutil.which(source["program"])


def news_read(args: dict) -> str:
    """Read current headlines from a news command-line tool and return them as
    plain sentences for speaking aloud. Optionally keep only the headlines that
    mention a keyword."""
    source_name = args.get("source", "bbc")
    section     = args.get("section", "world")
    keyword     = args.get("keyword", "").strip().lower()
    count       = min(int(args.get("count", 5)), NEWS_MAX_ITEMS)

    source = NEWS_SOURCES.get(source_name)
    if not source:
        return "Unknown news source " + repr(source_name) + ". Known: " + ", ".join(NEWS_SOURCES)
    if section not in source["sections"]:
        return "Unknown section " + repr(section) + ". Known: " + ", ".join(source["sections"])

    program = find_news_program(source)
    if not program:
        return source_name + " is not installed. Set " + source["env_var"] + " in .env."

    try:
        finished = subprocess.run(
            [program, section], capture_output=True, text=True, timeout=30,
        )
    except subprocess.TimeoutExpired:
        return source_name + " news timed out."
    if finished.returncode != 0:
        return source_name + " news failed: " + finished.stderr.strip()[:200]

    items = []
    for line in finished.stdout.splitlines():
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            continue   # progress lines such as 'fetching section ...'

    if keyword:
        items = [i for i in items
                 if keyword in (i.get("title", "") + " " + i.get("description", "")).lower()]
    if not items:
        return "No " + source_name + " headlines found" + (" mentioning " + repr(keyword) if keyword else "") + "."

    sentences = []
    for item in items[:count]:
        sentences.append(item["title"] + ". " + item.get("description", "")
                         + " (" + item.get("published", "time unknown") + ")")
    return "\n\n".join(sentences)


NEWS_READ_SCHEMA = {
    "type": "function",
    "function": {
        "name": "news_read",
        "description": ("Get current news headlines (one line each, no detail) from a "
                        "news service. Use for \"what's in the news\". For explaining "
                        "a story, use research instead. Optionally filter by a "
                        "keyword such as a country or city."),
        "parameters": {
            "type": "object",
            "properties": {
                "source":  {"type": "string",
                            "enum": list(NEWS_SOURCES),
                            "description": "News service, not a section. Default bbc."},
                "section": {"type": "string",
                            "enum": list(NEWS_SOURCES["bbc"]["sections"]),
                            "description": "Part of the news to read. Default world."},
                "keyword": {"type": "string", "description": "Only headlines mentioning this word, e.g. Ukraine."},
                "count":   {"type": "integer", "description": "How many headlines, at most " + str(NEWS_MAX_ITEMS) + ". Default 5."},
            },
            "required": [],
        },
    },
}


# ─── Research (Perplexity Agent API) ──────────────────────────────────────────

# Added to a research result that failed or found nothing. The persona
# sees it only on those turns, so it needn't sit in every prompt.
RESEARCH_TELL_OWNER = ("Tell the owner plainly that the research didn't find "
                       + "an answer, and why, and don't answer from guesswork instead.")


def research_sources(response: dict) -> list[dict]:
    """Every source Perplexity's searches found, from all its search_results items, in id order."""
    sources = []
    for item in response.get("output", []):
        if item.get("type") == "search_results":
            sources.extend(item.get("results", []))

    sources.sort(key=lambda source: source.get("id", 0))
    return sources


def research_answer(response: dict) -> str:
    """Perplexity's written answer: the text parts of its message items, joined."""
    parts = []
    for item in response.get("output", []):
        if item.get("type") == "message":
            for content in item.get("content", []):
                if content.get("type") == "output_text":
                    parts.append(content.get("text", ""))

    return "\n\n".join(parts)


def research(args: dict) -> dict | str:
    """
    Ask Perplexity to research a question and return its answer with a
    numbered source list. Depth picks the preset (see RESEARCH_PRESETS) and
    the time limit; an unknown depth is treated as "normal". Which depths a
    persona may choose on its own is decided in persona_llm.py.
    """
    api_key = os.environ.get("PPLX_API_KEY")
    if not api_key:
        return "Research is not configured -- no PPLX_API_KEY set in .env."

    query = args.get("query", "")
    depth = args.get("depth", "quick")
    if depth not in RESEARCH_PRESETS:
        depth = "normal"

    timeout = RESEARCH_TIMEOUTS[depth]

    try:
        reply = httpx.post(
            "https://api.perplexity.ai/v1/agent",
            headers = {"Authorization": "Bearer " + api_key},
            json    = {"preset": RESEARCH_PRESETS[depth], "input": query},
            timeout = timeout,
        )
    except httpx.TimeoutException:
        return ("Research (" + depth + ") timed out after " + str(timeout) + " seconds. "
                + RESEARCH_TELL_OWNER)

    except httpx.HTTPError as problem:
        return ("Research could not reach Perplexity: " + type(problem).__name__ + ". "
                + RESEARCH_TELL_OWNER)

    if reply.status_code != 200:
        return ("Research failed: " + str(reply.status_code) + " " + reply.text[:200] + " "
                + RESEARCH_TELL_OWNER)

    response = reply.json()
    answer   = research_answer(response)
    sources  = research_sources(response)

    # Perplexity marks claims with source ids, "[web:3]" or "[3]". The
    # persona would read those out loud, so they come out of the answer;
    # the numbered list below keeps which sources were used.
    marker = r"\[(web:)?\d+\]"
    answer = re.sub(marker, "", answer).strip()

    # Nothing found: say so first, so the persona reports it rather than
    # filling the gap with a guess.
    if not answer and not sources:
        text = ("Research found nothing: no answer and no sources for "
                + repr(query) + ". " + RESEARCH_TELL_OWNER)
        return {"text": text, "data": response, "found": False}

    lines = []
    if not sources:
        lines = ["Note: research found no sources for this, so the answer below "
                 + "is unsupported. Tell the owner no sources were found.", ""]

    lines = lines + [answer, "", "Sources:"]
    for source in sources:
        lines.append(str(source.get("id")) + ". " + (source.get("title") or "")
                     + " (" + (source.get("date") or "no date") + ") " + (source.get("url") or ""))

    return {"text": "\n".join(lines), "data": response, "found": True}


RESEARCH_SCHEMA = {
    "type": "function",
    "function": {
        "name": "research",
        "description": ("Research a question on the web with Perplexity, which searches, "
                        "reads and answers with sources. Use it first, and on its own, "
                        "when the owner says \"look up\" or \"research\", or asks a "
                        "question that needs current facts or an explanation."),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The question, as a full sentence."},
                "depth": {"type": "string",
                          "description": ("quick: one search, for single facts. "
                                          "normal: several searches, for explanations "
                                          "and current events. Default quick.")},
            },
            "required": ["query"],
        },
    },
}


# ─── Read Research ────────────────────────────────────────────────────────────

def read_research(args: dict) -> str:
    """
    One of the persona's earlier research results, in full, by the file
    name its prompt lists (see persona_research_files.py).
    """
    name = args.get("file", "")
    return persona_research_files.read_research(name)


READ_RESEARCH_SCHEMA = {
    "type": "function",
    "function": {
        "name": "read_research",
        "description": ("Read one of your earlier research results in full, by the "
                        "file name listed under \"Older research\" in your prompt. "
                        "Use it when the owner asks about earlier research, "
                        "instead of researching the same question again."),
        "parameters": {
            "type": "object",
            "properties": {
                "file": {"type": "string", "description": "The file name, exactly as listed."},
            },
            "required": ["file"],
        },
    },
}


# ─── Show Research ────────────────────────────────────────────────────────────

HUB_URL = "http://127.0.0.1:8400"    # the hub, for tools that show things on screen


def show_research(args: dict, persona: str) -> str:
    """
    Open the persona's whole research result, with its source links, in
    the owner's "Research from Sal" window (see persona_research_window.py).
    Needs the persona's name, so its TOOLS entry has "needs_persona".
    """
    request = {"persona": persona, "file": args.get("file", "")}
    answer  = httpx.post(HUB_URL + "/research/show", json=request, timeout=5.0)

    if answer.status_code == 404:
        return "Nothing shown: you have no research result by that name."

    answer.raise_for_status()

    return ("The full research result, " + answer.json()["name"] + ", is open on the "
            + "owner's screen with its source links. Just say it's there; don't read it out.")


SHOW_RESEARCH_SCHEMA = {
    "type": "function",
    "function": {
        "name": "show_research",
        "description": ("Show the owner a research result in full, with clickable "
                        "source links, in a window on their screen. Use it when the "
                        "answer is longer than you can say in a few sentences, or "
                        "when the owner asks for the sources, links or details. "
                        "Leave out file for your newest research."),
        "parameters": {
            "type": "object",
            "properties": {
                "file": {"type": "string",
                         "description": "An older research file name from your prompt; leave out for the newest."},
            },
        },
    },
}


# ─── Open a Source ────────────────────────────────────────────────────────────

OPEN_SOURCES_MAX = 5    # most links opened by one request, so a mishearing can't open 15 tabs

# One line of a research file's source list: "5. Title (date) https://..."
SOURCE_LINE = r"^(\d+)\. (.*) (https?://\S+)$"


def research_for_sources(persona: str) -> dict:
    """
    The research whose sources "open number 5" means: the one showing in
    the persona's research window, or else its newest. {"name", "text"};
    both "" if the persona has none.
    """
    try:
        answer = httpx.get(HUB_URL + "/research/shown/" + persona, timeout=5.0)
        shown  = answer.json()
        if shown["name"]:
            return shown
    except httpx.HTTPError:
        pass

    newest = persona_research_files.recent_research(persona)
    if not newest:
        return {"name": "", "text": ""}

    return {"name": newest[0]["name"], "text": newest[0]["text"]}


def source_list(text: str) -> dict:
    """The numbered sources in a research file's text: number -> (title, url)."""
    sources    = {}
    in_sources = False

    for line in text.splitlines():
        if line == "Sources:":
            in_sources = True
            continue

        found = re.match(SOURCE_LINE, line)
        if in_sources and found:
            sources[int(found.group(1))] = (found.group(2), found.group(3))

    return sources


def open_source(args: dict, persona: str) -> str:
    """
    Open sources from the persona's research in the owner's own browser,
    by their numbers in the source list (via the hub's /open_link). Needs
    the persona's name, so its TOOLS entry has "needs_persona".
    """
    numbers = args.get("numbers") or []

    # A model may send one number on its own instead of a list.
    if not isinstance(numbers, list):
        numbers = [numbers]

    research = research_for_sources(persona)
    if not research["name"]:
        return "Nothing opened: you have no research with sources."

    sources = source_list(research["text"])
    lines   = []

    for number in numbers[:OPEN_SOURCES_MAX]:
        try:
            number = int(number)
        except (TypeError, ValueError):
            lines.append("No source " + repr(number) + ": not a number.")
            continue

        if number not in sources:
            lines.append("No source " + str(number) + ": this research has "
                         + str(len(sources)) + " sources.")
            continue

        # The hub checks the page after opening it, so allow it time.
        title, url = sources[number]
        answer = httpx.post(HUB_URL + "/open_link", json={"url": url}, timeout=15.0)
        result = answer.json()

        if not result["opened"]:
            lines.append("Couldn't open source " + str(number) + ": " + result["problem"] + ".")
        elif result["problem"]:
            lines.append("Opened source " + str(number) + ", " + title + ", but "
                         + result["problem"] + ". Tell the owner.")
        else:
            lines.append("Opened source " + str(number) + ", " + title + ", in the owner's browser.")

    if len(numbers) > OPEN_SOURCES_MAX:
        lines.append("Only the first " + str(OPEN_SOURCES_MAX) + " were opened; ask the owner "
                     + "before opening more.")

    if not lines:
        return "Nothing opened: no source numbers were given."

    return "\n".join(lines) + "\n(From " + research["name"] + ".) Name what opened, briefly."


OPEN_SOURCE_SCHEMA = {
    "type": "function",
    "function": {
        "name": "open_source",
        "description": ("Open sources from your research in the owner's web browser, by "
                        "their numbers in the source list, when the owner says \"open "
                        "number 5\" or \"open 2 and 7\". Uses the research showing in "
                        "the research window, or else your newest."),
        "parameters": {
            "type": "object",
            "properties": {
                "numbers": {"type": "array", "items": {"type": "integer"},
                            "description": "The source numbers, e.g. [5] or [2, 7]."},
            },
            "required": ["numbers"],
        },
    },
}


# ─── Pop-up Alert ─────────────────────────────────────────────────────────────


def popup(args: dict, persona: str) -> str:
    """
    Show the owner an alert from this persona: a card in the persona's
    "Alert from Sal" window, plus a desktop notification (see
    persona_popup.py). Needs the persona's name, so its TOOLS entry has
    "needs_persona". The owner's button press comes back to the persona
    later, as a new turn, not as this tool's result.
    """
    message = args.get("message", "")
    title   = args.get("title", "")
    buttons = args.get("buttons") or []

    # A model may send one button as a plain string instead of a list.
    if isinstance(buttons, str):
        buttons = [buttons]

    if not message:
        return "No alert shown: the popup tool needs a message."

    request = {"persona": persona, "message": message, "title": title, "buttons": buttons}
    answer  = httpx.post(HUB_URL + "/popup", json=request, timeout=5.0)
    answer.raise_for_status()
    alert = answer.json()

    shown_buttons = " / ".join(alert["buttons"])

    return ("Alert " + str(alert["id"]) + " is showing on the owner's screen, with "
            + "buttons " + shown_buttons + ". When the owner presses one, you will "
            + "hear which, as a new turn. Don't say they have answered until then.")


POPUP_SCHEMA = {
    "type": "function",
    "function": {
        "name": "popup",
        "description": ("Show the owner an alert window on screen, with a desktop "
                        "notification. Use it for things the owner must not miss, "
                        "or when they need to answer by pressing a button. The "
                        "owner's answer comes back to you later as a new turn."),
        "parameters": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "What the alert says, in a sentence or two."},
                "title":   {"type": "string", "description": "A short heading for the alert, e.g. \"Dentist\"."},
                "buttons": {"type": "array", "items": {"type": "string"},
                            "description": ("Button labels, e.g. [\"Leaving now\", \"Postpone\"]. "
                                            "Leave out for a single Okay.")},
            },
            "required": ["message"],
        },
    },
}


# ─── Timers ───────────────────────────────────────────────────────────────────

# A persona's timers live in the hub (see persona_timers.py); these tools
# set, list and cancel them over the hub's /timers routes. Each needs the
# persona's name: it sets timers for itself, and may only see and cancel
# its own.

def timer_line(timer: dict) -> str:
    """
    One timer as the persona reads it, what before when, so a shortened
    read-back keeps the what: "Timer 11: Lunch with George — Wednesday at
    11:30 AM (in 1 day 22 hours)".
    """
    due     = persona_timers.due_moment(timer)
    seconds = (due - datetime.now()).total_seconds()
    note    = timer["note"].strip().rstrip(".")

    text = ("Timer " + str(timer["id"]) + ": " + note + " — " + persona_timers.spoken_when(due)
            + " (in " + persona_timers.duration_text(seconds) + ")")

    if timer["repeat_minutes"]:
        text = text + ", repeating every " + persona_timers.duration_text(timer["repeat_minutes"] * 60)

    return text


def own_timers(persona: str) -> list[dict]:
    """This persona's waiting timers, soonest first, from the hub."""
    answer = httpx.get(HUB_URL + "/timers/" + persona, timeout=5.0)
    answer.raise_for_status()
    return answer.json()


def set_timer(args: dict, persona: str) -> str:
    """
    Set a timer for this persona: at a local time, or some minutes from
    now, perhaps repeating. When it fires, the persona gets its note back
    as a new turn (see deliver_timer in persona_hub.py). If the hub
    refuses the time, the persona reads why, so it can try again.
    """
    note = args.get("note", "")
    if not note:
        return "No timer set: set_timer needs a note saying what to do when it fires."

    request = {
        "persona":        persona,
        "note":           note,
        "at":             args.get("at") or "",
        "in_minutes":     args.get("in_minutes") or 0,
        "repeat_minutes": args.get("repeat_minutes") or 0,
    }
    answer = httpx.post(HUB_URL + "/timers", json=request, timeout=5.0)

    if answer.status_code == 400:
        return "No timer set: " + answer.json()["detail"]

    answer.raise_for_status()
    timer = answer.json()

    return ("Set. " + timer_line(timer) + "\nWhen it fires, you will get your note back"
            + " as a new turn. Read the day and time back to the owner so they can correct it.")


def list_timers(args: dict, persona: str) -> str:
    """This persona's waiting timers, one line each, soonest first."""
    timers = own_timers(persona)
    if not timers:
        return "You have no timers set."

    lines = [timer_line(timer) for timer in timers]
    return "Your timers, soonest first:\n" + "\n".join(lines)


def cancel_timer(args: dict, persona: str) -> str:
    """
    Cancel one of this persona's waiting timers by its id. Another
    persona's timer is refused as if it weren't there.
    """
    try:
        timer_id = int(args.get("id"))
    except (TypeError, ValueError):
        return "Nothing cancelled: cancel_timer needs a timer id, a number. Use list_timers to find it."

    mine = [timer for timer in own_timers(persona) if timer["id"] == timer_id]
    if not mine:
        return ("Nothing cancelled: you have no waiting timer " + str(timer_id)
                + ". Use list_timers to see yours.")

    line   = timer_line(mine[0])
    answer = httpx.post(HUB_URL + "/timers/cancel/" + str(timer_id), timeout=5.0)
    answer.raise_for_status()

    return "Cancelled. It was " + line


SET_TIMER_SCHEMA = {
    "type": "function",
    "function": {
        "name": "set_timer",
        "description": ("Set a timer for yourself. When it fires you get your note back as a new "
                        "turn, and decide then whether to speak, show a popup, or stay quiet. "
                        "Use it for reminders, appointments and anything the owner asks you to do "
                        "later. Give either 'at' or 'in_minutes'."),
        "parameters": {
            "type": "object",
            "properties": {
                "note":           {"type": "string",
                                   "description": ("A note to yourself: what to do when it fires, e.g. "
                                                   "\"Remind the owner to leave for the dentist "
                                                   "(appointment 3:30). Use a popup with buttons "
                                                   "Leaving now / Postpone.\"")},
                "at":             {"type": "string",
                                   "description": ("When, in local 24-hour time: \"YYYY-MM-DD HH:MM\", "
                                                   "e.g. \"2026-12-22 15:00\". Work it out from the "
                                                   "date and time in your prompt.")},
                "in_minutes":     {"type": "number",
                                   "description": "Or: how many minutes from now."},
                "repeat_minutes": {"type": "number",
                                   "description": ("Repeat every this many minutes after the first "
                                                   "time: 60 hourly, 1440 daily. Leave out for once.")},
            },
            "required": ["note"],
        },
    },
}


LIST_TIMERS_SCHEMA = {
    "type": "function",
    "function": {
        "name": "list_timers",
        "description": ("List your waiting timers with their ids, notes and times. Whenever the "
                        "owner asks what is scheduled, call this rather than answering from memory: "
                        "timers may have been cancelled or changed since. Also use it before "
                        "cancel_timer if you're not sure of the id."),
        "parameters": {"type": "object", "properties": {}},
    },
}


CANCEL_TIMER_SCHEMA = {
    "type": "function",
    "function": {
        "name": "cancel_timer",
        "description": ("Cancel one of your timers by its id. If the owner names it by what it is "
                        "(\"cancel the hourly alert\"), call list_timers first to find the id."),
        "parameters": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "The timer's id, e.g. 7."},
            },
            "required": ["id"],
        },
    },
}


# ─── Registry ──────────────────────────────────────────────────────────────────

TOOLS = {
    "web_search":    {"schema": WEB_SEARCH_SCHEMA,    "run": web_search},
    "news_read":     {"schema": NEWS_READ_SCHEMA,     "run": news_read},
    "research":      {"schema": RESEARCH_SCHEMA,      "run": research},
    "read_research": {"schema": READ_RESEARCH_SCHEMA, "run": read_research},
    "popup":         {"schema": POPUP_SCHEMA,         "run": popup,         "needs_persona": True},
    "show_research": {"schema": SHOW_RESEARCH_SCHEMA, "run": show_research, "needs_persona": True},
    "open_source":   {"schema": OPEN_SOURCE_SCHEMA,   "run": open_source,   "needs_persona": True},
    "set_timer":     {"schema": SET_TIMER_SCHEMA,     "run": set_timer,     "needs_persona": True},
    "list_timers":   {"schema": LIST_TIMERS_SCHEMA,   "run": list_timers,   "needs_persona": True},
    "cancel_timer":  {"schema": CANCEL_TIMER_SCHEMA,  "run": cancel_timer,  "needs_persona": True},
}
