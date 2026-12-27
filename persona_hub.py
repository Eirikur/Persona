#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "fastapi",
#     "uvicorn",
#     "httpx",
#     "python-dotenv",
# ]
# ///


"""Persona Hub — voice assistant routing server.

Merges speech and keyboard input, dispatches to personas, and serves the chat UI.
Single input source feeds four destinations: system commands, shell commands,
the active habitat (persona group), or a broadcast to all loaded personas.
"""


import asyncio
import difflib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import uvicorn
import httpx
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from dotenv import load_dotenv
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from persona_schemas import (
    CONVERSATION_TIMEOUT, DATA_DIR, DEFAULT_MODELS, DROPPED_DIR, DROPPED_FONT_DIR,
    DROPPED_PREFIX, DROPPED_VOICE_DIR, LEMONADE_URL, LOCAL_MODEL_SERVERS, LOG_PROMPTS, NO_SPEECH_FILE,
    PRESET_VOICES, PROVIDER_NAMES, QUIET_REPLY, QUIET_REQUESTS,
    REPLY_WAIT, REPLY_WAIT_DEEP, RESEARCH_DEEP_PHRASES, RESEARCH_PRESETS,
    SERVICE_KEY_CHECKS, SPEECH_EVENT_TYPES, Persona, VoiceProfile, clean_setup_name, load, save,
    save_persona_settings, save_roster, save_setup,
)
from persona_scripts import SCRIPTS, script_output
import persona_backstage
import persona_data_window
import persona_lemonade_downloads
import persona_memory_window
import persona_models_window
import persona_owner_direction
import persona_memory
import persona_popup
import persona_prompts
import persona_research_files
import persona_text_filter
import persona_timers
import persona_wake
import persona_research_window
from persona_side_window import close_windows

load_dotenv()   # API keys from .env (mem0's, for persona_memory.py)

# The hub's output goes to logs/hub.log, and Python holds file output back
# in 8 KB blocks. Write each line as it is printed instead, so the Logs tab
# shows what happened when it happened -- including lines printed later by
# background threads, like mem0's saves.
sys.stdout.reconfigure(line_buffering=True)


class QuietRequests(logging.Filter):
    """Keep the web server from logging the requests in QUIET_REQUESTS."""

    def filter(self, record) -> bool:
        """False (drop the line) if it's one of QUIET_REQUESTS, else True."""
        line = record.getMessage()

        for request in QUIET_REQUESTS:
            if request in line:
                return False

        return True


# uvicorn writes one "access" line per request; this drops the noisy ones.
logging.getLogger("uvicorn.access").addFilter(QuietRequests())

from persona_model_lists import (
    MAX_SPOKEN_MODELS, announcement, announcement_lines, gone_models, load_list,
    looks_like_glitch, model_variant, new_models, save_list,
)
from persona_prices import changed_prices, load_prices, price_change_text, save_prices
from persona_log_tailer import looks_like_error, recent_lines, start_tailing


# ─── Configuration ────────────────────────────────────────────────────────────

PORT              = 8400
LLM_URL           = "http://127.0.0.1:8401"

# Lemonade takes 20-35 s to load a model into memory, and does it on the
# first request. At startup the hub asks it to load the local personas'
# model at once, so that wait isn't on the owner's first question.
LEMONADE_LOAD_WAIT    = 60    # seconds to wait for Lemonade to answer at all
LEMONADE_LOAD_TIMEOUT = 300   # seconds a load may take
SPEECH_OUTPUT_URL = "http://127.0.0.1:8402"
SPEECH_INPUT_URL  = "http://127.0.0.1:8403"

# False on a text-only machine (see NO_SPEECH_FILE). Read once at startup.
SPEECH_INSTALLED = not NO_SPEECH_FILE.exists()

# A recording that starts within this long after a persona stops talking
# still counts as hearing the persona: the last word may still be leaving
# the speaker, and the voice detector opens a moment after sound begins.
SELF_HEAR_MARGIN = 1.0   # seconds

# Voice input caught while a persona talks is held and replayed once the
# persona is done -- unless it is mostly the persona's own words coming back
# through the mic. ECHO_OVERLAP is the share of a transcript's words that must
# also be in a recent reply for it to count as that echo and be dropped.
ECHO_OVERLAP   = 0.6
REPLIES_KEPT   = 3     # how many recent replies the echo check compares against

SUMMARY_SPEAKER = "system"   # persona whose voice speaks script results (SAY: lines)
SHUTDOWN_GRACE  = 2.0   # seconds to wait for a reload's SSE reconnect before really shutting down

# Every new chat bubble tries to get the owner's attention, so Persona doesn't
# keep listening unnoticed behind other windows. Two independent alerts, each
# safe to flip off on its own:
#   - RAISE_CHAT_WINDOW uses wmctrl, which needs X11 -- it won't do anything
#     useful under a native Wayland session.
#   - NOTIFY_ON_BUBBLE uses notify-send (freedesktop.org desktop
#     notifications over D-Bus), which works the same under X11 and Wayland,
#     so it keeps alerting even if RAISE_CHAT_WINDOW quietly stops working
#     after a future Wayland migration.
CHAT_WINDOW_TITLE  = "Persona Chat"   # must match <title> in persona_chat.html

# The chat window's title follows its tab (TAB_TITLES in persona_chat.html),
# so finding the window means trying each of these. Keep the two in step.
CHAT_WINDOW_TITLES = (
    "Persona Chat",
    "Persona Trace",
    "Persona Logs",
    "Persona Settings",
    "Persona Personas",
    "Persona Test",
)
RAISE_CHAT_WINDOW  = True
NOTIFY_ON_BUBBLE   = True

# Providers that run on this machine rather than over the network -- the chat
# UI shows local providers in plain text and remote ones in the highlight
# color, so a glance says whether a reply left the box.
LOCAL_PROVIDERS = ("ollama", "lemonade", "unsloth", "echo")

# What the bubble shows for a provider, where the plain name would confuse.
# The echo provider is not a service, so its bubble just says "internal"
# ("local" could mean anything on this machine or the LAN).
PROVIDER_LABELS = {
    "echo": "internal",
}

# Longest voice sample a drop may carry. The speech engine reads the whole
# sample into memory: a 35 MB (three-minute) wav grew the speech service to
# 16 GB and got it killed, while 10 MB samples are fine.
MAX_VOICE_BYTES = 12_000_000

# The first four bytes of a dropped font file say what kind it is.
FONT_SIGNATURES = {
    b"\x00\x01\x00\x00": ".ttf",
    b"true":             ".ttf",
    b"OTTO":             ".otf",
    b"wOFF":             ".woff",
    b"wOF2":             ".woff2",
}

# Sample used when a voice profile names no file of its own.
DEFAULT_VOICE_SAMPLE = "audio/bird-dream.wav"


# ─── Dispatch Tables ──────────────────────────────────────────────────────────

# Shell commands triggered by voice. Each key is matched against normalized input.
COMMANDS: dict[str, str] = {
    "firefox":     "~/scripts/toggle.sh Firefox ~/Applications/firefox/firefox",
    "thunderbird": "~/scripts/toggle.sh Thunderbird thunderbird",
    "email":       "~/scripts/toggle.sh Thunderbird thunderbird",
    "emacs":       "wmctrl -R 'ξmacs:' || emacsclient -n -a '' ",
    "restart":     "~/Proj/Persona/persona_start.sh &> ~/Proj/Persona/persona.log",
}

# Spoken commands that run a script from SCRIPTS (persona_scripts.py). The chat
# window is told to show the Test tab and run it there. Each phrase must be the
# very START of the input, ignoring punctuation and case ("System, run test."
# matches "system run test").
#
# Never use a phrase that appears inside the canned test message ("Sal, this is
# a system test. Do you hear me?"): the pipeline check sends that text through
# dispatch(), so a phrase that matched it would make the check start itself.
SCRIPT_PHRASES: dict[str, str] = {
    "system run test":          "pipeline_check",
    "system check reply":       "pipeline_check",
    "system check recognition": "stt_check",
}

# Spoken command that writes everything unsaved (dropped fonts, roster changes)
# into the stored settings. Matched like SCRIPT_PHRASES: at the very start.
PERSIST_PHRASE = "system persist"

# Spoken command that gives a persona a built-in voice: "system voice sal george".
# Matched like PERSIST_PHRASE, then the persona name and preset name follow.
VOICE_PHRASE = "system voice "

# STT mishearing corrections. Applied to every input before dispatch.
MISHEARINGS: dict[str, str] = {
    "emax":     "emacs",
    "e-backs":  "emacs",
    "e-racks":  "emacs",
    "e-max":    "emacs",
    "imax":     "emacs",
    "solace":   "salice",
    "alice":    "salice",
    "sal ease": "salice",
    "salish":    "salice",
    "ciao":     "salice",

}

# Words that stop a persona mid-speech. While a persona talks, they count
# anywhere in a short recording ("Echo, stop", "uh... hush"): the mic often
# catches a few other words before the owner's. "be quiet" also switches the
# room to named mode. See is_stop_request().
STOP_WORDS = (
    "stop",
    "hush",
    "be quiet",
)
STOP_MAX_WORDS = 8   # more of the owner's own words than this is a sentence, not a stop

# Phrases that open (or bring forward) the data window, which shows what the
# personas' tools returned. Matched as whole words anywhere in the input,
# so "show the data, please" works too. The "open" forms are here because a
# persona with the open_source tool would otherwise take "open backstage"
# as a request to it.
DATA_PHRASES = (
    "show data",
    "show the data",
    "show me data",
    "show me the data",
    "open data",
    "open the data",
)

# Phrases that open (or bring forward) the Backstage window, which shows
# everything behind each reply. Matched like DATA_PHRASES. Whisper may
# write the word as one or two, so both are here.
BACKSTAGE_PHRASES = (
    "show backstage",
    "show back stage",
    "show the backstage",
    "show the back stage",
    "show me backstage",
    "show me back stage",
    "open backstage",
    "open back stage",
    "open the backstage",
    "open the back stage",
)

# Phrases that open (or bring forward) the Memory window, which shows what
# mem0 looked up and kept. Matched like DATA_PHRASES. Whisper won't write
# "mem0", so the spoken forms say "memory"; "show mem0" is for typing.
MEMORY_PHRASES = (
    "show memory",
    "show the memory",
    "show me memory",
    "show me the memory",
    "show memories",
    "show the memories",
    "show me the memories",
    "show mem zero",
    "show mem0",
    "open memory",
    "open the memory",
    "open memories",
    "open the memories",
    "open mem0",
)

# Phrases that open (or bring forward) the Models window: every provider's
# models, with this startup's new and gone ones. Matched like DATA_PHRASES.
MODELS_PHRASES = (
    "show models",
    "show the models",
    "show me the models",
    "open models",
    "open the models",
    "show persona models",
    "show the persona models",
    "open persona models",
    "open the persona models",
    "open models window",
    "open model window",
    "open the model window",
    "show models window",
    "show model window",
    "show the model window",
)

# Phrases that close a side window, matched like DATA_PHRASES. Each list
# goes with a window title pattern in close_window_command(). Research
# windows are one per persona ("Research from Sal"); one phrase closes all.
DATA_CLOSE_PHRASES = (
    "close data",
    "close the data",
)

BACKSTAGE_CLOSE_PHRASES = (
    "close backstage",
    "close back stage",
    "close the backstage",
    "close the back stage",
)

MODELS_CLOSE_PHRASES = (
    "close models",
    "close the models",
    "close persona models",
    "close the persona models",
    # As Whisper has heard them (2026-12-23):
    "closed models",
    "close model window",
    "close the model window",
    "close models window",
    "closed model window",
)

MEMORY_CLOSE_PHRASES = (
    "close memory",
    "close the memory",
    "close memories",
    "close the memories",
    "close mem0",
)

RESEARCH_CLOSE_PHRASES = (
    "close research",
    "close the research",
    "close sources",
    "close the sources",
)

# Phrases that route input to all loaded personas simultaneously.
BROADCAST_PHRASES = (
    "hi gang",    "hello gang",    "hey gang",
    "hi everyone","hello everyone","hey everyone",
)


# ─── Runtime State ────────────────────────────────────────────────────────────

state          = load()

# The chat room comes back as it was left: joining and leaving are saved
# as they happen (see save_roster). Names no longer known are dropped. If
# nobody is left, Echo starts alone, so there is always someone to answer.
room = []
for name in state.loaded_personas:
    if name in state.personas:
        room.append(name)

if not room:
    room = ["echo"]

state.loaded_personas = room
state.active_persona  = room[0]

speaking       = False   # True from the moment a reply goes out until its audio ends

# What this startup's provider check found, for the Persona Models window:
# per provider key, {"name", "models" (fresh list), "new", "gone"}. Gone
# models are known only here, until the next restart; nothing saves them.
model_changes = {}

# Several replies can be on their way to speech output at once (speech
# output plays them one after another). `speaking` stays True until the
# last of them ends, so the first one finishing doesn't open the mic to the
# others.
replies_in_flight = 0
replies_lock      = threading.Lock()
playing        = False   # True only once the audio is actually audible (after rendering)
last_spoke     = 0.0
last_speaker   = "Sal"     # display name of the persona who spoke most recently
recent_replies = []        # text of the last few spoken replies, newest last (for the echo check)

# Voice input heard over a persona, oldest first, waiting to be replayed one
# at a time as each round of speech finishes. The lock keeps two finishing
# rounds from replaying the same input.
held_inputs    = []
held_lock      = threading.Lock()

# Self-hear verdicts. A recording that began while a persona was talking (or
# just after) has the persona's voice in it, so its transcript is ignored.
# The verdict is taken when the recording starts and handed on when it stops,
# because the transcript arrives after the stop -- by then a new recording
# may already have started.
recording_heard_persona = False   # the recording in progress
finished_heard_persona  = False   # the last recording that ended (its text comes next)

# A stop means "be silent now": voice input recorded before it, mostly the
# persona's own voice, is dropped rather than held and replayed afterwards.
# Start times are handed on from recording to transcript like the verdicts above.
recording_began = 0.0   # when the recording in progress started
finished_began  = 0.0   # when the last recording that ended started
last_stop       = 0.0   # when a stop word last silenced a persona

MODE           = "named"   # "named" = wake-word required, "open" = always listening
IN_CONVERSATION_WITH = []     # named mode: personas the owner is talking with, [] = nobody
conversation_timer   = None   # threading.Timer that ends the conversation, or None
replying             = False  # True while /converse has personas thinking or talking

# Held while personas reply, so replies take turns: an alert answer that
# arrives while Sal is talking waits until she has finished.
reply_lock = threading.Lock()
MUTED          = False     # True = ignore voice input; typed input still goes through
MEM0_ON        = True      # True = mem0 picks memories for each prompt (Settings tab box); on at startup
RESEARCH_DEPTH = "auto"    # research depth from the Settings tab; "auto" = the persona chooses
shutdown_timer = None      # pending threading.Timer, or None if no shutdown is queued


# ─── FastAPI App & SSE Event Bus ──────────────────────────────────────────────

app = FastAPI(title="Persona Chat", description="AI model habitat")
app.mount("/ui", StaticFiles(directory=Path(__file__).parent, html=True), name="ui")

# Dropped fonts (and voices) are served from the data folder, outside the
# repo. persona_install.sh makes the folder; check_dir=False lets the hub
# start without it, and a drop makes it on first use.
app.mount("/dropped", StaticFiles(directory=DROPPED_DIR, check_dir=False), name="dropped")

event_queues: list[asyncio.Queue]          = []
event_loop:   asyncio.AbstractEventLoop | None = None


@app.on_event("startup")
async def startup_event():
    """Initialize the event loop and warm up the active LLM to reduce first-turn latency."""
    global event_loop
    event_loop = asyncio.get_running_loop()

    start_tailing(emit_log_line)

    # Pop-up alerts kept from before the restart (see persona_popup.py).
    # Any still open are marked missed; the announcer shows them again
    # shortly, then re-announces open alerts every 5 minutes.
    persona_popup.load()
    persona_popup.mark_missed()
    persona_popup.start_announcer(CHAT_WINDOW_TITLE)

    # Timers kept from before the restart; any that came due while the hub
    # was down fire on the checker's first pass (see persona_timers.py).
    persona_timers.load()
    persona_timers.start_checker(timer_fired)
    rearm_wake()

    threading.Thread(target=check_providers, daemon=True).start()
    threading.Thread(target=load_local_model, daemon=True).start()
    threading.Thread(target=watch_lemonade_downloads, daemon=True).start()

    # Warmup the active persona's LLM to avoid first-turn latency (e.g. Ollama loading)
    try:
        active_name = state.active_persona
        persona = state.personas.get(active_name)
        if persona:
            print(f"Warming up LLM for {active_name} ({persona.provider})...")
            async with httpx.AsyncClient() as client:
                await client.post(f"{LLM_URL}/v1/chat/completions", timeout=60.0, json={
                    "provider":      persona.provider,
                    "model":         persona.model,
                    "system_prompt": persona_prompt(active_name),
                    "messages":      [{"role": "user", "content": "warmup"}],
                })
            print("LLM warmup complete.")
    except Exception as e:
        print(f"LLM warmup failed: {e}")


def emit(event_type: str, text: str, **extra) -> None:
    """Push a generic event to all connected SSE clients, flagged if its text reads as an error."""
    if not event_loop:
        return

    if "error" not in extra:
        extra["error"] = event_type not in SPEECH_EVENT_TYPES and looks_like_error(text)

    data = json.dumps({"type": event_type, "text": text, **extra})
    for q in event_queues:
        asyncio.run_coroutine_threadsafe(q.put(data), event_loop)



def effective_model(persona: Persona) -> str:
    """The model this persona's replies come from: its own setting, else its provider's default ("just an echo" for echo)."""
    return persona.model or DEFAULT_MODELS.get(persona.provider, "")


def voice_label(voice: VoiceProfile) -> str:
    """The name shown on the bubble: the voice's label if it has one, else its sample file name without directory or extension."""
    return voice.label or Path(voice.sample_file or DEFAULT_VOICE_SAMPLE).stem


def dropped_file_name(persona_name: str, kind: str, original_name: str, extension: str) -> str:
    """
    The file name a dropped voice or font is saved under, e.g.
    "major-voice_BontempsS3.wav" or "sal-font_Illusion-Regular.otf".

    The persona's shown name, lower case, then the kind, then the dropped
    file's own name, so the source can still be found. Dropping the same
    file again gives the same name and replaces the old copy.
    """
    return display_name(persona_name).lower() + "-" + kind + "_" + Path(original_name).stem + extension


def font_url(font_path: str) -> str:
    """
    Where the chat page loads a persona's font from.

    A dropped font lives in the data folder and is served at /dropped/...;
    any other path is a repo file, which the page finds next to itself.
    """
    if font_path.startswith(DROPPED_PREFIX):
        return "/" + font_path

    return font_path


def display_name(persona_name: str) -> str:
    """What the owner calls a persona: its key with a capital letter, e.g.
    "Sal" for "sal". Matches personaDisplayName() in persona_chat.html."""
    return persona_name.capitalize()


def persona_key(shown_name: str) -> str | None:
    """The internal key for a display name, e.g. "sal" for "Sal"; None if no persona has that name."""
    for persona_name in state.personas:
        if display_name(persona_name) == shown_name:
            return persona_name

    return None


def persona_prompt(persona_name: str) -> str:
    """
    This persona's system prompt, before memories and overheard exchanges
    are added: its personas/<name>/prompt.md file if it has one, else the
    text in state.json (see persona_prompts.py). A file that can't be used
    is reported in hub.log and the Trace tab.
    """
    persona = state.personas[persona_name]
    folder  = display_name(persona_name).lower()

    text, problems = persona_prompts.base_prompt(persona, folder)

    for problem in problems:
        line = display_name(persona_name) + ": " + problem
        print(line)
        emit("log", line, error=True)

    return text


def emit_persona_turn(persona_name: str, text: str, provider: str, model: str, voice: str) -> None:
    """Push a persona response event to all connected SSE clients."""
    announce_bubble(persona_name, text)
    if not event_loop:
        return
    data = json.dumps({
        "type":           "persona_turn",
        "persona":        persona_name,
        "text":           text,
        "provider":       PROVIDER_LABELS.get(provider, provider),
        "provider_local": provider in LOCAL_PROVIDERS,
        "model":          model,
        "voice":          voice,
    })
    for q in event_queues:
        asyncio.run_coroutine_threadsafe(q.put(data), event_loop)


def emit_log_line(entry: dict) -> None:
    """Push one new service log line to all connected SSE clients."""
    emit("service_log", entry["text"], source=entry["source"], time=entry["time"],
         full=entry["full"], color=entry["color"], error=entry["error"])


def emit_mic_level(level: float) -> None:
    """Push a raw microphone brightness reading (0..1) to all connected SSE clients."""
    if not event_loop:
        return
    data = json.dumps({"type": "mic_level", "level": level})
    for q in event_queues:
        asyncio.run_coroutine_threadsafe(q.put(data), event_loop)


# ─── Attention Alerts ──────────────────────────────────────────────────────────

def chat_window_focused() -> bool:
    """
    True if the Persona Chat window (or the data window) already has focus.

    Checked via xdotool's active-window title rather than a window id, so
    there's no id-format bookkeeping to get wrong. Any failure here (no
    xdotool, no active window, X server hiccup) reports False rather than
    raising, so a broken check just means an alert fires when it didn't
    strictly need to -- never the other way around.
    """
    try:
        name = subprocess.check_output(
            ["xdotool", "getactivewindow", "getwindowname"],
            stderr=subprocess.DEVNULL, timeout=1,
        ).decode().strip()
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False
    # The side windows count too: raising the chat window over one while
    # the owner reads it would hide what they asked to see.
    side_windows = (
        persona_data_window.DATA_WINDOW_TITLE,
        persona_backstage.BACKSTAGE_WINDOW_TITLE,
        persona_memory_window.MEMORY_WINDOW_TITLE,
        persona_models_window.MODELS_WINDOW_TITLE,
    )

    # An alert window ("Alert from Sal") counts too, and so does a
    # research window ("Research from Sal").
    if name.startswith(persona_popup.ALERT_WINDOW_PREFIX):
        return True

    if name.startswith(persona_research_window.RESEARCH_WINDOW_PREFIX):
        return True

    return name in CHAT_WINDOW_TITLES or name in side_windows


def raise_chat_window() -> None:
    """Bring the Persona Chat window to the front, via wmctrl (X11 only)."""
    if not RAISE_CHAT_WINDOW:
        return

    # -F: the title must match exactly, so a terminal whose title merely
    # mentions Persona is never raised. wmctrl exits 1 when nothing matches.
    try:
        for title in CHAT_WINDOW_TITLES:
            result = subprocess.run(["wmctrl", "-F", "-R", title],
                                    stderr=subprocess.DEVNULL, timeout=2)
            if result.returncode == 0:
                return
    except FileNotFoundError:
        print("raise_chat_window: wmctrl not found -- skipping")
    except subprocess.TimeoutExpired:
        print("raise_chat_window: wmctrl didn't answer -- skipping")


def notify_new_bubble(summary: str, body: str) -> None:
    """
    Pop a desktop notification for a new chat bubble.

    Uses notify-send, which goes over the standard freedesktop.org D-Bus
    notifications API -- unlike raise_chat_window, this keeps working
    unchanged under Wayland, so it's the fallback that survives a future
    desktop migration even if window-raising quietly stops working.
    """
    if not NOTIFY_ON_BUBBLE:
        return

    try:
        subprocess.Popen(["notify-send", summary, body])
    except FileNotFoundError:
        print("notify_new_bubble: notify-send not found -- skipping")


def announce_bubble(summary: str, body: str) -> None:
    """Run both attention alerts for a newly-added chat bubble, unless the window already has focus."""
    if chat_window_focused():
        return
    raise_chat_window()
    notify_new_bubble(summary, body)


@app.get("/events")
async def events():
    """
    SSE endpoint — clients connect here to receive real-time chat events.

    A reload tears the page down and reconnects here within a fraction of a
    second, so a fresh connection cancels any shutdown that reload's unload
    handler just queued. Only a real window close, with no reconnect, lets
    that shutdown actually run.
    """
    global shutdown_timer
    if shutdown_timer is not None:
        print("reconnect seen -- cancelling queued shutdown")
        shutdown_timer.cancel()
        shutdown_timer = None

    q: asyncio.Queue = asyncio.Queue()
    event_queues.append(q)

    async def generate():
        try:
            while True:
                try:
                    data = await asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {data}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            try:
                event_queues.remove(q)
            except ValueError:
                pass

    return StreamingResponse(generate(), media_type="text/event-stream", headers={
        "Cache-Control":    "no-cache",
        "X-Accel-Buffering": "no",
    })


# ─── LLM & Speech Clients ─────────────────────────────────────────────────────

def llm(persona: Persona, system_prompt: str, messages: list[dict], research_depth: str = "auto") -> str:
    """
    Send a prompt to the LLM service and return the response string,
    cleaned up (see persona_text_filter.py).
    messages is the conversation so far, ending with the newest input
    (see persona_memory.py); the system prompt goes separately.

    research_depth is how deep any research call in this reply goes ("auto"
    lets the persona choose). Deep research can take minutes, so the hub
    then waits REPLY_WAIT_DEEP for the reply instead of REPLY_WAIT.
    """
    if LOG_PROMPTS:
        print(persona_memory.prompt_text(display_name(persona.name), system_prompt, messages))

    wait = REPLY_WAIT
    if research_depth in ("deep", "deepest"):
        wait = REPLY_WAIT_DEEP

    r = httpx.post(f"{LLM_URL}/v1/chat/completions", timeout=wait, json={
        "provider":       persona.provider,
        "model":          persona.model,
        "system_prompt":  system_prompt,
        "messages":       messages,
        "tools":          persona.tools,
        "persona":        display_name(persona.name),
        "research_depth": research_depth,
    })
    r.raise_for_status()

    # A model that says nothing sends no content at all; treat that as "".
    reply = r.json()["choices"][0]["message"]["content"] or ""

    return persona_text_filter.clean_reply(reply)


def research_depth_for(text: str) -> str:
    """
    The research depth for one input: the Settings tab's choice, raised to
    "deep" if the input says one of RESEARCH_DEEP_PHRASES ("dig deep").
    A spoken phrase never lowers a deeper Settings choice.
    """
    asked_for_deep = False
    for phrase in RESEARCH_DEEP_PHRASES:
        if phrase in text.lower():
            asked_for_deep = True

    if asked_for_deep and RESEARCH_DEPTH not in ("deep", "deepest"):
        return "deep"

    return RESEARCH_DEPTH


def speak(response_text: str, voice_prompt: str) -> None:
    """
    Send text to the speech output service.

    If the service is down, dies mid-reply (it has been killed for running
    out of memory), or times out, say so in the log and carry on: the reply
    stays on screen and the caller still finishes its turn.

    On a text-only machine there is nothing to call, so do nothing.
    """
    if not SPEECH_INSTALLED:
        return

    # A dropped voice is stored relative to the data folder; speech output
    # runs in the repo folder, so it needs the full path.
    if voice_prompt.startswith(DROPPED_PREFIX):
        voice_prompt = str(DATA_DIR / voice_prompt)

    try:
        httpx.post(f"{SPEECH_OUTPUT_URL}/speak", timeout=120.0, json={
            "text":         response_text,
            "voice_prompt": voice_prompt,
        }).raise_for_status()
    except httpx.HTTPError as problem:
        reason = type(problem).__name__
        print(f"speech output failed: {reason} {problem}")
        emit("log", "speech output failed (" + reason + ") -- no audio for that reply")


def say(persona_name: str, text: str, shown: str = "") -> None:
    """
    Show text as this persona's reply and speak it in their voice.
    If shown is given, the bubble shows that instead, and text is only
    spoken (a short spoken line, with the details on screen).

    From now until the audio ends, `speaking` is True (`playing` turns True
    once rendering is done and sound starts), and afterwards the time it
    stopped is noted. Together these let recording_start() tell when the
    microphone is hearing the persona, so it does not answer itself (see
    SELF_HEAR_MARGIN). Every spoken reply goes through here, including the
    summaries scripts ask for.
    """
    global speaking, playing, last_spoke, last_speaker, replies_in_flight

    if not text.strip():
        print(f"persona {persona_name}: empty reply, nothing to say")
        return

    persona = state.personas[persona_name]
    voice   = state.voices.get(persona.voice, state.voices["default"])

    bubble_text = shown or text
    emit_persona_turn(persona_name, bubble_text, persona.provider, effective_model(persona), voice_label(voice))
    last_speaker = display_name(persona_name)

    with replies_lock:
        replies_in_flight += 1
        speaking = True

    recent_replies.append(text)
    del recent_replies[:-REPLIES_KEPT]

    try:
        # Time speech synthesis
        speak_start = time.time()
        speak(text, voice.sample_file or DEFAULT_VOICE_SAMPLE)
        speak_duration = time.time() - speak_start
        print(f"Speech output triggered in {speak_duration:.2f}s")
    finally:
        with replies_lock:
            replies_in_flight -= 1
            if replies_in_flight == 0:
                speaking   = False
                playing    = False
            last_spoke = time.time()


def ignored_reason() -> str:
    """Say why voice input is being ignored right now: reply still rendering,
    audio playing, or the recording began while the persona was talking."""
    if speaking and not playing:
        return "while " + last_speaker + "'s reply was still rendering (not yet audible)"

    if speaking:
        return "while " + last_speaker + " was speaking"

    return "recording began while " + last_speaker + " was speaking, or just after"


def say_summary(text: str, shown: str = "") -> None:
    """Speak a script's SAY: line in SUMMARY_SPEAKER's voice, so Sal never
    reads out reports on herself. If shown is given, the bubble shows that
    instead of text (see say())."""
    say(SUMMARY_SPEAKER, text, shown)
    speech_finished()


def speech_finished() -> None:
    """Tell the chat page this round of speech is over, then replay the
    oldest held voice input, if any (see hold_input)."""
    emit("speak_done", "")
    replay_held_input()


# ─── Provider Check ───────────────────────────────────────────────────────────

PROVIDER_CHECK_WAIT = 120   # seconds to wait for the LLM service, chat page and speech-out

# How alike a new model's name must be to a gone one (0 to 1, difflib's
# ratio) to be offered as its replacement, as for a rename such as
# "qwen-3.8-27b" -> "qwen-3.8-27b-instruct".
RENAME_LIKENESS = 0.8


def wait_until(ready, seconds: float) -> bool:
    """Call ready() every two seconds until it returns True, or give up
    after this many seconds. Returns whether it became ready."""
    give_up_at = time.time() + seconds

    while time.time() < give_up_at:
        if ready():
            return True
        time.sleep(2)

    return False


def answers_http(url: str) -> bool:
    """True if anything answers at this URL, even "not found": the service is up."""
    try:
        httpx.get(url, timeout=2.0)
        return True
    except httpx.HTTPError:
        return False


def load_local_model() -> None:
    """
    If any persona is on the "lemonade" provider, ask Lemonade to load its
    model now, in the background, instead of on the owner's first
    question. Lemonade keeps one LLM loaded at a time, so if the local
    personas use different models only the first is loaded, and the
    others will load (and swap) when they are spoken to.
    """
    # A room saved with personas on two local servers is warned about once,
    # when the chat page and speech-out are up to show and say it.
    wait_until(lambda: len(event_queues) > 0, PROVIDER_CHECK_WAIT)
    if SPEECH_INSTALLED:
        wait_until(lambda: answers_http(SPEECH_OUTPUT_URL + "/docs"), PROVIDER_CHECK_WAIT)

    for pname in state.loaded_personas:
        if local_server_conflict(pname):
            warn_local_server_conflict(pname)
            break

    models = []
    for persona in state.personas.values():
        if persona.provider == "lemonade" and effective_model(persona) not in models:
            models.append(effective_model(persona))

    if not models:
        return

    if len(models) > 1:
        print("local model: personas use " + str(len(models)) + " Lemonade models; "
              + "only one stays loaded, so switching between them will reload")

    if not wait_until(lambda: answers_http(LEMONADE_URL + "/health"), LEMONADE_LOAD_WAIT):
        text = "local model: Lemonade isn't answering, so " + models[0] + " wasn't loaded"
        print(text)
        emit("log", text, error=True)
        return

    started = time.time()
    try:
        answer = httpx.post(LEMONADE_URL + "/load", json={"model_name": models[0]},
                            timeout=LEMONADE_LOAD_TIMEOUT)
        answer.raise_for_status()
    except httpx.HTTPError as problem:
        text = "local model: loading " + models[0] + " failed: " + type(problem).__name__
        print(text)
        emit("log", text, error=True)
        return

    text = "local model: " + models[0] + " loaded (" + str(round(time.time() - started)) + " s)"
    print(text)
    emit("log", text)


def check_providers() -> None:
    """
    At startup, fetch every provider's model list through the LLM service.
    A list that comes back proves the provider's URL (and key) work. Each
    result goes to TRACE; it's flagged as an error when the URL is broken,
    or when a persona actually uses that provider.

    The list is kept (persona_model_lists.py). Models not in the kept list
    are named in TRACE, and System says so out loud. The first listing for
    a provider is only kept, not announced.

    Runs in its own thread, and first waits for the chat page (or TRACE
    lines would be sent to nobody) and for speech-out (or System couldn't
    speak). Everything is also printed, for the hub log.
    """
    wait_until(lambda: answers_http(LLM_URL + "/docs"), PROVIDER_CHECK_WAIT)
    wait_until(lambda: len(event_queues) > 0, PROVIDER_CHECK_WAIT)

    if SPEECH_INSTALLED:
        wait_until(lambda: answers_http(SPEECH_OUTPUT_URL + "/docs"), PROVIDER_CHECK_WAIT)

    # First the keys that don't go through the LLM service, so they are
    # still checked if the LLM service doesn't answer.
    check_service_keys()

    try:
        # Up to 10 s per model list and 10 s per price list, one provider
        # after another, so allow well over a minute.
        answers = httpx.get(LLM_URL + "/provider_models", timeout=120.0).json()
    except httpx.HTTPError as problem:
        print(f"provider check failed: {problem}")
        emit("log", "provider check failed: the LLM service didn't answer (" + type(problem).__name__ + ")", error=True)
        return

    providers_in_use = set(persona.provider for persona in state.personas.values())
    models_in_use    = set(effective_model(persona) for persona in state.personas.values())

    # What System says, and what its bubble shows: the same, except that
    # new models are listed one per line on screen.
    spoken = []
    shown  = []

    for answer in answers:
        provider = answer["provider"]
        status   = answer["status"]
        models   = answer["models"]
        name     = PROVIDER_NAMES.get(provider, provider)

        price_lines = check_prices(provider, name, answer.get("prices", {}), models_in_use)
        spoken.extend(price_lines)
        shown.extend(price_lines)

        if status != "ok":
            text    = "provider " + name + ": " + status + " -- " + answer["reason"]
            serious = status == "bad_url" or provider in providers_in_use
            if not serious:
                text = text + " (no persona uses it)"
            print(text)
            emit("log", text, error=serious)
            continue

        kept = load_list(provider)

        # A list much shorter than last time is kept out, not believed.
        if kept is not None and looks_like_glitch(kept, models):
            text = ("provider " + name + ": answered with only " + str(len(models))
                    + " models (had " + str(len(kept)) + "), so the old list is kept")
            print(text)
            emit("log", text, error=provider in providers_in_use)
            continue

        save_list(provider, models)

        if kept is None:
            text = "provider " + name + ": OK, " + str(len(models)) + " models (first listing, kept for next time)"
            print(text)
            emit("log", text, error=False)
            continue

        added = new_models(kept, models)
        gone  = gone_models(kept, models)

        model_changes[provider] = {
            "name":   name,
            "models": models,
            "new":    added,
            "gone":   gone,
        }

        missing = missing_model_alerts(provider, name, added, gone)
        spoken.extend(missing)
        shown.extend(missing)

        text = ("provider " + name + ": OK, " + str(len(models)) + " models, "
                + str(len(added)) + " new, " + str(len(gone)) + " gone")
        if added:
            text = text + "; new: " + ", ".join(added)
            spoken.append(announcement(name, added))
            shown.append(announcement_lines(name, added))
        if gone:
            text = text + "; gone: " + ", ".join(gone)
        print(text)
        emit("log", text, error=False)

    # More new models than System names ("... and 30 more"): the whole list
    # goes on screen, in the Models window.
    overflow = False
    for changes in model_changes.values():
        if len(changes["new"]) > MAX_SPOKEN_MODELS:
            overflow = True

    if overflow:
        spoken.append("See the Persona Models window.")
        shown.append("See the Persona Models window (say \"show models\" to bring it back).")
        threading.Thread(target=persona_models_window.show_window,
                         args=(CHAT_WINDOW_TITLE,), daemon=True).start()

    if spoken:
        say_summary(" ".join(spoken), "\n\n".join(shown))


def closest_new_model(model: str, candidates: list[str]) -> list[str]:
    """
    The new model most likely to be a gone one renamed, as a list of one
    (or empty). A name that extends the old one wins, the shortest if
    several ("qwen-3.8-27b" -> "qwen-3.8-27b-instruct"); otherwise the most
    alike, if at least RENAME_LIKENESS alike.
    """
    longer = []
    for candidate in candidates:
        if candidate.startswith(model):
            longer.append(candidate)

    if longer:
        longer.sort(key=len)
        return [longer[0]]

    return difflib.get_close_matches(model, candidates, n=1, cutoff=RENAME_LIKENESS)


def missing_model_alerts(provider: str, name: str, added: list[str], gone: list[str]) -> list[str]:
    """
    For each persona whose model at this provider has gone, a System alert
    with a fix: "Use <closest new model>" (if one looks like a rename),
    "Open Personas tab", or "Okay". Returns what System should say about
    them, one sentence per persona.
    """
    sentences = []

    for pname, persona in state.personas.items():
        model = effective_model(persona)
        if persona.provider != provider or model not in gone:
            continue

        message = (display_name(pname) + "'s model " + model
                   + " is gone from " + name + ".")
        buttons = []
        actions = {}

        # Only the same variant (":batch", ":free" or none), so the fix
        # never moves a persona onto a batch or free version by accident.
        candidates = []
        for new_model in added:
            if model_variant(new_model) == model_variant(model):
                candidates.append(new_model)

        closest = closest_new_model(model, candidates)
        if closest:
            message = message + " The closest new one is " + closest[0] + "."
            use = "Use " + closest[0]
            buttons.append(use)
            actions[use] = {"kind": "set_model", "persona": pname,
                            "provider": provider, "model": closest[0]}

        buttons.append("Open Personas tab")
        actions["Open Personas tab"] = {"kind": "show_personas", "persona": pname}
        buttons.append("Okay")

        send_alert(display_name(SUMMARY_SPEAKER), "Model gone", message, buttons, actions)
        sentences.append(display_name(pname) + "'s model is gone from " + name + ".")

    return sentences


def check_service_keys() -> None:
    """
    At startup, test the keys of services that aren't LLM providers
    (SERVICE_KEY_CHECKS in persona_schemas.py): Perplexity for the research
    tool, and mem0. Each gets one free call that needs its key. A refused
    key goes to TRACE as an error. A missing key, or no answer, is noted
    without the error mark: a network hiccup shouldn't look like a bad key.
    """
    for name in SERVICE_KEY_CHECKS:
        key_env, url, scheme = SERVICE_KEY_CHECKS[name]
        text, serious = service_key_result(name, key_env, url, scheme)
        print(text)
        emit("log", text, error=serious)


def service_key_result(name: str, key_env: str, url: str, scheme: str) -> tuple[str, bool]:
    """
    Test one service's key with one call to a URL that needs it. Returns
    the line for TRACE, and whether it counts as an error (only a refused
    key does).
    """
    key = os.environ.get(key_env, "")
    if not key:
        return "service " + name + ": no key (" + key_env + " in .env)", False

    headers = {"Authorization": scheme + key}

    try:
        reply = httpx.get(url, headers=headers, timeout=10.0)
    except httpx.HTTPError as problem:
        return "service " + name + ": no answer -- " + type(problem).__name__, False

    if reply.status_code in (401, 403):
        text = ("service " + name + ": key_rejected -- "
                + str(reply.status_code) + " " + reply.text[:200])
        return text, True

    if reply.status_code != 200:
        return "service " + name + ": unexpected answer " + str(reply.status_code), False

    return "service " + name + ": key OK", False


def check_prices(provider: str, name: str, prices: dict, models_in_use: set) -> list[str]:
    """
    Keep one provider's fresh prices (persona_prices.py) and report any
    that changed since last time. Every change goes to TRACE and the hub
    log; only changes to models a persona uses are returned, for System to
    say out loud. OpenRouter alone lists hundreds of models, and most
    changes there don't matter to us.

    Empty prices mean none were published or the fetch failed: the kept
    ones stay. The first prices for a provider are only kept, not reported.
    """
    if not prices:
        return []

    kept = load_prices(provider)
    save_prices(provider, prices)

    if kept is None:
        text = "provider " + name + ": " + str(len(prices)) + " prices (first listing, kept for next time)"
        print(text)
        emit("log", text, error=False)
        return []

    spoken = []

    for model in changed_prices(kept, prices):
        text = price_change_text(name, model, kept[model], prices[model])
        print(text)
        emit("log", text, error=False)

        if model in models_in_use:
            spoken.append(text)

    return spoken


# ─── Lemonade Downloads ───────────────────────────────────────────────────────

def watch_lemonade_downloads() -> None:
    """
    Every few seconds, ask Lemonade how its downloads are going, and tell
    the owner when one finishes or fails, whether or not the Models window
    is open. Quiet while Lemonade isn't answering.
    """
    seen       = {}
    first_look = True

    while True:
        time.sleep(persona_lemonade_downloads.WATCH_SECONDS)

        try:
            jobs     = persona_lemonade_downloads.downloads()
            happened = persona_lemonade_downloads.news(seen, jobs, first_look)
        except persona_lemonade_downloads.LemonadeError:
            continue

        first_look = False

        for event in happened:
            lemonade_download_ended(event)


def lemonade_download_ended(event: dict) -> None:
    """
    A download finished or failed. A finished model joins Lemonade's saved
    model list at once, so it's in the Personas picker now and the next
    startup check doesn't announce it as new. System says which.
    """
    name = persona_lemonade_downloads.listed_name(event["model_name"])

    if event["what"] == "finished":
        models = load_list("lemonade") or []
        if name not in models:
            models.append(name)
            models.sort()
            save_list("lemonade", models)

        text = "Lemonade finished downloading " + name
        print(text)
        emit("log", text)
    else:
        text = "Lemonade couldn't download " + name
        if event["error"]:
            text = text + ": " + event["error"]
        print(text)
        emit("log", text, error=True)

    # Wait for any reply in progress to finish, so System doesn't speak in
    # the middle of a persona's answer (see reply_lock).
    with reply_lock:
        say_summary(text + ".")


# ─── Held Voice Input ─────────────────────────────────────────────────────────

def plain_words(text: str) -> list[str]:
    """Lowercase words only, punctuation dropped, so two texts can be compared word by word."""
    not_a_word = r"[^a-z0-9' ]+"
    return re.sub(not_a_word, " ", text.lower()).split()


def sounds_like_echo(text: str) -> bool:
    """
    True when most of this transcript's words are in a recent reply: the
    mic picked up a persona's own voice. ECHO_OVERLAP sets "most".

    A short answer like "yes" counts as echo if the reply also said "yes";
    a recording of the owner and the persona at once lands in between.
    """
    heard = plain_words(text)
    if not heard:
        return True

    reply_words = set()
    for reply in recent_replies:
        reply_words.update(plain_words(reply))

    matching = [word for word in heard if word in reply_words]
    return len(matching) / len(heard) >= ECHO_OVERLAP


def hold_input(text: str, heard_from: str = "") -> None:
    """Keep voice input heard over a persona, to replay once speech finishes.
    heard_from: the mic direction's label for its bubble, if any."""
    with held_lock:
        held_inputs.append(text)

    print(f"held (spoke over {last_speaker}): {text!r}")
    emit("held", "until " + last_speaker + " finishes: " + text)

    # The bubble shows now, where it was said, marked as waiting. Without it
    # the owner sees the persona's next replies with none of their own words
    # in between, for as long as a slow model keeps the persona talking.
    emit("user_turn", text, speaker="you", held=True, direction=heard_from)

    # A recording that began while the persona talked can end after the
    # persona is done. Then no round of speech is left to replay it, so
    # replay it now.
    if not speaking:
        replay_held_input()


def replay_held_input() -> None:
    """
    Send the oldest held voice input through the normal voice path, as if
    it had just been heard. Only one at a time: its own reply ends in
    speech_finished(), which replays the next. Runs in its own thread so
    the round that just finished can return.
    """
    with held_lock:
        if not held_inputs:
            return
        text = held_inputs.pop(0)

    print(f"replaying held input: {text!r}")
    request = ThinkRequest(text=text, replayed=True)
    threading.Thread(target=converse, args=(request,), daemon=True).start()


# ─── Stop Words ───────────────────────────────────────────────────────────────

def is_stop_request(text: str, check_echo: bool) -> bool:
    """
    True when this input asks a talking persona to stop: a short recording
    with one of STOP_WORDS anywhere in it ("stop", "Echo, stop", "hush").

    With check_echo, a recording that is mostly the persona's own words is
    not a stop: "don't stop now" in her reply, coming back through the mic,
    must not cut her off. But only if her reply has a stop word in it: if
    not, the stop word came from the owner, however much of her the mic
    caught too ("...across the table. Stop."). A stop word said on its own
    always counts.
    """
    words = plain_words(text)

    # Count only the owner's words: the mic often catches a sentence of the
    # persona's before the stop, and that shouldn't make it "too long".
    reply_words = set()
    for reply in recent_replies:
        reply_words.update(plain_words(reply))

    owner_words = [word for word in words if word not in reply_words]
    if len(owner_words) > STOP_MAX_WORDS:
        return False

    spoken = " ".join(words)

    remaining = spoken
    for stop_word in STOP_WORDS:
        pattern   = r"\b" + re.escape(stop_word) + r"\b"
        remaining = re.sub(pattern, " ", remaining)

    if remaining == spoken:
        return False    # no stop word in it

    if not remaining.split():
        return True     # nothing but stop words

    if check_echo and replies_have_stop_word() and sounds_like_echo(spoken):
        return False

    return True


def replies_have_stop_word() -> bool:
    """True when a recent persona reply has one of STOP_WORDS in it."""
    for reply in recent_replies:
        reply_words = " ".join(plain_words(reply))

        for stop_word in STOP_WORDS:
            pattern = r"\b" + re.escape(stop_word) + r"\b"
            if re.search(pattern, reply_words):
                return True

    return False


def stop_speaking(normalized: str) -> None:
    """
    Silence the persona that is talking, and forget voice input held while
    it talked: after a stop, nothing queued should start it up again.
    "be quiet" also switches the room to named mode.
    """
    global MODE, last_stop

    print(f"stop: {normalized!r}")
    emit("heard", normalized)

    # Clear the held input before stopping the audio: the stopped reply
    # finishes at once, and its speech_finished() would replay the next one.
    last_stop = time.time()

    with held_lock:
        dropped = len(held_inputs)
        held_inputs.clear()

    if dropped:
        print(f"stop: dropped {dropped} held input(s)")

    if SPEECH_INSTALLED:
        httpx.post(f"{SPEECH_OUTPUT_URL}/stop", timeout=5.0)

    if "be quiet" in " ".join(plain_words(normalized)):
        MODE = "named"
        print("mode → named")
        end_conversation("told to be quiet")


# ─── Conversation ─────────────────────────────────────────────────────────────

# In named mode, naming a persona starts a conversation with it. Until it
# ends, lines without a name go to that persona alone; the others in the
# room stay quiet. It ends CONVERSATION_TIMEOUT seconds after the last line
# or reply, on "go quiet", when the persona leaves the room, or when the
# room switches to open mode.

def members_text() -> str:
    """The conversation's members as display names, e.g. "Sal" or "Sal, Echo"."""
    return ", ".join(display_name(name) for name in IN_CONVERSATION_WITH)


def start_conversation(persona_name: str) -> None:
    """
    Make this persona the one the owner is talking with, and tell the chat
    page. IN_CONVERSATION_WITH is a list so that a conversation can later
    hold several personas; for now naming a persona replaces whoever was
    in it.

    A new list is assigned rather than the old one changed, so code that
    read the list a moment ago keeps a list that doesn't change under it.
    """
    global IN_CONVERSATION_WITH

    already_talking      = IN_CONVERSATION_WITH == [persona_name]
    IN_CONVERSATION_WITH = [persona_name]
    restart_conversation_clock()

    if already_talking:
        return

    print("in conversation with " + members_text())
    emit("conversation", "", members=IN_CONVERSATION_WITH)
    emit("log", "in conversation with " + members_text())


def leave_conversation(persona_name: str, reason: str) -> None:
    """Take one persona out of the conversation; with nobody left, it ends."""
    global IN_CONVERSATION_WITH

    if persona_name not in IN_CONVERSATION_WITH:
        return

    remaining = [name for name in IN_CONVERSATION_WITH if name != persona_name]
    if not remaining:
        end_conversation(reason)
        return

    IN_CONVERSATION_WITH = remaining
    print("conversation: " + reason + ", still with " + members_text())
    emit("conversation", "", members=IN_CONVERSATION_WITH)
    emit("log", "conversation: " + reason + ", still with " + members_text())


def end_conversation(reason: str) -> None:
    """End the conversation, if there is one, and tell the chat page why."""
    global IN_CONVERSATION_WITH, conversation_timer

    if conversation_timer:
        conversation_timer.cancel()
        conversation_timer = None

    if not IN_CONVERSATION_WITH:
        return

    names = members_text()
    IN_CONVERSATION_WITH = []

    print("conversation with " + names + " ended: " + reason)
    emit("conversation", "", members=[])
    emit("log", "conversation with " + names + " ended (" + reason + ")")


def restart_conversation_clock() -> None:
    """Give the conversation another CONVERSATION_TIMEOUT seconds from now."""
    global conversation_timer

    if conversation_timer:
        conversation_timer.cancel()
        conversation_timer = None

    if not IN_CONVERSATION_WITH:
        return

    conversation_timer = threading.Timer(CONVERSATION_TIMEOUT, conversation_clock_ran_out)
    conversation_timer.daemon = True
    conversation_timer.start()


def conversation_clock_ran_out() -> None:
    """
    Called when the conversation's time is up. A persona still thinking
    (research can take minutes) or talking (a long spoken reply) gets
    another round; otherwise the conversation ends.
    """
    if replying or speaking:
        restart_conversation_clock()
        return

    end_conversation("quiet for " + str(int(CONVERSATION_TIMEOUT)) + " seconds")


# ─── Dispatch Logic ───────────────────────────────────────────────────────────

def absent_persona_named(spoken_words: str, loaded: list[str]) -> str:
    """
    Return the persona whose name is the first word of the input, if that
    persona is not in the chat room. Otherwise return an empty string.

    Used in named mode, where talking to someone who isn't here would
    otherwise get no reply and no sign of why. System is skipped: its
    name starts commands, and it never sits in the room.
    """
    words = spoken_words.split()
    if not words:
        return ""
    first_word = words[0]

    for pname, persona in state.personas.items():
        if pname in loaded or pname == SUMMARY_SPEAKER:
            continue
        if first_word in persona.wake_words:
            return pname

    return ""


def close_window_command(spoken_words: str) -> bool:
    """
    If the input says to close a side window ("close backstage", "close
    the research"), close it and return True. Returns False otherwise, and
    the input goes on through dispatch.
    """
    commands = (
        (DATA_CLOSE_PHRASES,      "^" + persona_data_window.DATA_WINDOW_TITLE + "$",   "data"),
        (BACKSTAGE_CLOSE_PHRASES, "^" + persona_backstage.BACKSTAGE_WINDOW_TITLE + "$", "Backstage"),
        (MEMORY_CLOSE_PHRASES,    "^" + persona_memory_window.MEMORY_WINDOW_TITLE + "$", "Memory"),
        (MODELS_CLOSE_PHRASES,    "^" + persona_models_window.MODELS_WINDOW_TITLE + "$", "Models"),
        (RESEARCH_CLOSE_PHRASES,  "^" + persona_research_window.RESEARCH_WINDOW_PREFIX, "research"),
    )

    for phrases, title_pattern, window in commands:
        for phrase in phrases:
            if " " + phrase + " " in " " + spoken_words + " ":
                closed = close_windows(title_pattern)
                print(window + " window: close (" + str(closed) + " closed)")
                emit("log", "closing the " + window + " window")
                return True

    return False


def dispatch(text: str, typed: bool = False, replayed: bool = False,
             heard_from: str = "") -> tuple[list[str], bool]:
    """
    Decide which loaded personas should respond to this input, and whether
    it should show up as a chat bubble at all. heard_from is the mic
    direction's label for voice input ("you · 182°"; see
    persona_owner_direction.py), shown on a held input's bubble.

    Returns (persona_names, show_bubble). persona_names is empty when no
    response is needed. show_bubble is False only for voice input dropped
    by the self-hear guard below, so Sal hearing her own voice doesn't
    raise the chat window or fire a notification either.

    replayed is True for voice input that was held because it was spoken
    over a persona (see hold_input); it already passed the guard once.

    Typed input always reaches full dispatch; in named mode it still must
    start with a loaded persona's wake word (e.g. typing "salice ..."
    addresses just Sal) unless a conversation is in effect, so that with
    several personas loaded, typing a plain sentence doesn't page all of
    them at once.

    Routing order:
      1. Apply MISHEARINGS corrections
      2. STOP_WORDS        → interrupt speech, return ([], True)
                             ("be quiet" also switches to named mode)
      3. Self-hear guard (voice only) → drop the persona's own echo, or
         hold the owner's words for later; return ([], False) either way
      4. PERSIST_PHRASE    → save state to disk, return ([], True)
         DATA_PHRASES      → open the data window, return ([], True)
         SCRIPT_PHRASES    → tell the chat window to run a script, return ([], True)
      5. COMMANDS match    → run shell command, return ([], True)
      6. Quiet phrases     → switch to named mode, return ([], True)
      7. BROADCAST_PHRASES → all loaded personas
      8. Named mode → persona whose wake word matches (and starts a
         conversation with it, see start_conversation). If the first word
         names a persona who is out of the room, System says so. A line
         with no name goes to the persona in conversation, if any, else [].
      9. Open mode  → all loaded personas
    """
    global MODE

    normalized = text.strip().lower().rstrip(".,!")
    original   = normalized

    # Whole-word replacement only: \b marks a word boundary, so "alice"
    # corrects to "salice" but the "alice" inside "salice" is left alone.
    for heard, intended in MISHEARINGS.items():
        pattern = r"\b" + re.escape(heard) + r"\b"
        normalized = re.sub(pattern, intended, normalized)

    # A persona is talking now, or this voice recording began while one was
    # (see recording_start).
    persona_talking = speaking or (not typed and finished_heard_persona)
    heard_persona   = persona_talking and not typed and not replayed

    # While a persona talks, a stop word anywhere in a short input stops it.
    # Otherwise only input that starts with "stop" does, so a question like
    # "how do I stop a process" still reaches the personas.
    if persona_talking and is_stop_request(normalized, check_echo=heard_persona):
        stop_speaking(normalized)
        return [], True

    if normalized.startswith("stop"):
        stop_speaking(normalized)
        return [], True

    # A persona's own voice reaching the mic would otherwise be free to
    # trigger COMMANDS, scripts, or a reply to itself. Stop words above are
    # the one voice command that must still get through, so a persona can be
    # interrupted by hand. Words that aren't the persona's own are the owner
    # talking over it: hold them until the persona is done.
    if heard_persona:
        if finished_began < last_stop:
            print(f"ignored (recorded before stop): {normalized!r}")
            emit("ignored", "recorded before the stop: " + original)
        elif sounds_like_echo(normalized):
            print(f"ignored (self-hear): {normalized!r}")
            emit("ignored", ignored_reason() + ": " + original)
        else:
            hold_input(text, heard_from)
        return [], False

    emit("heard", original)
    if normalized != original:
        emit("corrected", normalized)

    print(f"[{MODE}] dispatch: {normalized!r}")

    # Drop punctuation so "System, run test." reads as "system run test".
    not_a_word   = r"[^a-z0-9' ]+"
    spoken_words = " ".join(re.sub(not_a_word, " ", normalized).split())

    if spoken_words.startswith(PERSIST_PHRASE):
        words = spoken_words[len(PERSIST_PHRASE):].split()

        # "as" is optional: speech recognition often drops it.
        if words[:1] == ["as"]:
            words = words[1:]

        if words:
            reply = setup_command(words)
            print(reply)
            emit("log", reply)
            threading.Thread(target=say_summary, args=(reply,), daemon=True).start()
            return [], True

        save(state)
        print("state persisted")
        emit("log", "settings persisted")
        return [], True

    if spoken_words.startswith(VOICE_PHRASE):
        words = spoken_words[len(VOICE_PHRASE):].split()
        reply = voice_command(words)
        print(reply)
        emit("log", reply)
        return [], True

    if close_window_command(spoken_words):
        return [], True

    for phrase in DATA_PHRASES:
        if " " + phrase + " " in " " + spoken_words + " ":
            print("data window: show")
            emit("log", "showing the data window")
            threading.Thread(target=persona_data_window.show_window,
                             args=(CHAT_WINDOW_TITLE,), daemon=True).start()
            return [], True

    for phrase in BACKSTAGE_PHRASES:
        if " " + phrase + " " in " " + spoken_words + " ":
            print("backstage window: show")
            emit("log", "showing the Backstage window")
            threading.Thread(target=persona_backstage.show_window,
                             args=(CHAT_WINDOW_TITLE,), daemon=True).start()
            return [], True

    for phrase in MEMORY_PHRASES:
        if " " + phrase + " " in " " + spoken_words + " ":
            print("memory window: show")
            emit("log", "showing the Memory window")
            threading.Thread(target=persona_memory_window.show_window,
                             args=(CHAT_WINDOW_TITLE,), daemon=True).start()
            return [], True

    for phrase in MODELS_PHRASES:
        if " " + phrase + " " in " " + spoken_words + " ":
            print("models window: show")
            emit("log", "showing the Models window")
            threading.Thread(target=persona_models_window.show_window,
                             args=(CHAT_WINDOW_TITLE,), daemon=True).start()
            return [], True

    for phrase, script in SCRIPT_PHRASES.items():
        if spoken_words.startswith(phrase):
            print(f"script command: {script!r}")
            emit("run_script", script)
            return [], True

    for phrase, cmd in COMMANDS.items():
        if phrase in normalized:
            print(f"command: {cmd!r}")
            subprocess.Popen(cmd, shell=True)
            return [], True

    if "go quiet" in normalized or "be quiet" in normalized or "quiet mode" in normalized:
        MODE = "named"
        print("mode → named")
        end_conversation("told to go quiet")
        return [], True

    loaded = state.loaded_personas

    for phrase in BROADCAST_PHRASES:
        if normalized.startswith(phrase):
            return list(loaded), True

    if MODE == "named":
        for pname in loaded:
            persona = state.personas.get(pname)
            if not persona:
                continue
            for ww in persona.wake_words:
                if normalized.startswith(ww):
                    # Being named starts a conversation, so the rest of
                    # the exchange doesn't need a name on every line.
                    start_conversation(pname)
                    return [pname], True

        # Nobody here answers to that name. If it names someone who is
        # out of the room, System says so. The sentence doesn't start
        # with the name, so if the mic hears it, it won't call them again.
        missing = absent_persona_named(spoken_words, loaded)
        if missing:
            notice = "Nobody named " + display_name(missing) + " is in the room."
            print("named miss: " + missing)
            emit("log", notice)
            threading.Thread(target=say_summary, args=(notice,), daemon=True).start()
            return [], True

        # No name: the line goes to the personas the owner is talking with.
        # Read once: the clock's thread may end the conversation meanwhile.
        partners = [name for name in IN_CONVERSATION_WITH if name in loaded]
        if partners:
            restart_conversation_clock()
            return partners, True

        return [], True

    return list(loaded), True


# ─── API Routes ───────────────────────────────────────────────────────────────

class ThinkRequest(BaseModel):
    text:     str
    typed:    bool = False   # True = from chat box, skips the self-hear gate
    replayed: bool = False   # True = voice input held while a persona talked, now replayed
    speaker:  str  = "you"   # chat-bubble label for this input; overridden by e.g. the test trigger
    directions: list[int] = []   # mic speech angles of this recording (persona_mic_direction.py)


class ToolResult(BaseModel):
    persona:   str   # display name of the persona that called the tool
    question:  str   # the input that persona was answering
    tool:      str
    arguments: str   # exactly as the model sent them (JSON text)
    result:    str   # exactly as the model got it back
    data:      str = ""   # the tool's full structure as JSON text, if it has one


class Turn(BaseModel):
    persona:  str          # display name of the persona that replied
    provider: str
    model:    str
    steps:    list[dict]   # see step() in persona_llm.py
    cost:     float | None = None   # dollars; None when the price isn't known


class PopupRequest(BaseModel):
    persona: str                  # display name of the persona sending it, e.g. "Sal"
    message: str
    title:   str = ""             # the alert's own heading; the window title stays "Alert from Sal"
    buttons: list[str] = []       # none given = just "Okay"


class ResearchShowRequest(BaseModel):
    persona: str          # display name of the persona showing it, e.g. "Sal"
    file:    str = ""     # a research file name; "" = the persona's newest


class LinkRequest(BaseModel):
    url: str


class PersonaSettingsRequest(BaseModel):
    provider: str
    model:    str = ""   # "" = the provider's default (stored as None)


class PopupAnswer(BaseModel):
    button: str   # the label of the button the owner pressed


class LemonadeDownloadRequest(BaseModel):
    checkpoint: str   # repository id, e.g. "unsloth/Qwen3-0.6B-GGUF"
    source:     str   # "huggingface" or "modelscope"
    variant:    str   # e.g. "Q4_K_M"


class LemonadeControlRequest(BaseModel):
    job_id: str   # e.g. "model:user.Qwen3-0.6B-GGUF-Q4_K_M"
    action: str   # "pause", "resume", "cancel" or "remove"


class TimerRequest(BaseModel):
    persona:        str               # display name of the persona setting it, e.g. "Sal"
    note:           str               # what the persona wants to do when it fires
    at:             str   = ""        # "2026-12-22 15:00", local time; or else in_minutes
    in_minutes:     float = 0
    repeat_minutes: float = 0         # 0 = fires once


@app.get("/state")
def get_state():
    """Report current mode, the loaded roster, and the active persona's provider/model."""
    persona = state.personas[state.active_persona]
    return {
        "mode":                 MODE,
        "in_conversation_with": IN_CONVERSATION_WITH,
        "muted":                MUTED,
        "mem0":                 MEM0_ON,
        "research_depth":       RESEARCH_DEPTH,
        "persona":              state.active_persona,
        "provider":             persona.provider,
        "model":                persona.model,
        "loaded_personas":      state.loaded_personas,
        "personas":             list(state.personas),
        "persona_settings":     persona_settings(),
        "fonts":                {name: font_url(p.font) for name, p in state.personas.items() if p.font},
    }


def persona_settings() -> dict:
    """
    Each persona's own settings, keyed by persona name, for the Personas
    tab: for now its provider and model (None means the provider's default).
    """
    settings = {}

    for name, persona in state.personas.items():
        settings[name] = {
            "provider": persona.provider,
            "model":    persona.model,
        }

    return settings


# Before /models/{provider}: routes are tried in order, and that one would
# take "changes" for a provider name.
@app.get("/models/changes")
def get_model_changes():
    """
    What this startup's provider check found, for the Persona Models
    window: per provider, its name, fresh model list, and which models are
    new and which have gone since the list kept last time. Providers seen
    for the first time, or whose check failed, aren't included.
    """
    providers = []

    for provider, changes in model_changes.items():
        providers.append({
            "provider": provider,
            "name":     changes["name"],
            "models":   changes["models"],
            "new":      changes["new"],
            "gone":     changes["gone"],
        })

    return {"providers": providers}


@app.get("/models/{provider}")
def get_models(provider: str):
    """
    The models a provider offered at the last startup check (see
    persona_model_lists.py), sorted, and the model it uses by default.
    The list is empty if no check has saved one yet.
    """
    if provider not in DEFAULT_MODELS:
        raise HTTPException(status_code=404, detail="Unknown provider: " + provider)

    models = load_list(provider) or []

    return {
        "provider": provider,
        "default":  DEFAULT_MODELS[provider],
        "models":   models,
    }


# Lemonade downloads, for the Persona Models window's "Get models" view.
# The page asks the hub, the hub asks Lemonade (persona_lemonade_downloads.py),
# and Lemonade does the downloading. These live under /lemonade/, not
# /models/, so GET /models/{provider} can't mistake them for a provider.

def lemonade_failed(problem: persona_lemonade_downloads.LemonadeError) -> HTTPException:
    """Turn a Lemonade problem into an error answer the page can show as it is."""
    return HTTPException(status_code=502, detail=str(problem))


@app.get("/lemonade/search")
def lemonade_search(query: str, source: str = "huggingface"):
    """Search Hugging Face or ModelScope for GGUF models; "gguf" lists the most popular."""
    try:
        return persona_lemonade_downloads.search(query, source)
    except persona_lemonade_downloads.LemonadeError as problem:
        raise lemonade_failed(problem)


@app.get("/lemonade/downloaded")
def lemonade_downloaded():
    """The checkpoints of every model Lemonade already has, so the page can tick them."""
    try:
        return {"checkpoints": persona_lemonade_downloads.downloaded_checkpoints()}
    except persona_lemonade_downloads.LemonadeError as problem:
        raise lemonade_failed(problem)


@app.get("/lemonade/variants")
def lemonade_variants(checkpoint: str, source: str = "huggingface"):
    """
    One repository's variants with their sizes, plus the free space on
    Lemonade's model disk ("free_bytes"), so the page can grey out a
    variant that won't fit.
    """
    try:
        details = persona_lemonade_downloads.variants(checkpoint, source)
        details["free_bytes"] = persona_lemonade_downloads.free_bytes()
    except persona_lemonade_downloads.LemonadeError as problem:
        raise lemonade_failed(problem)

    return details


@app.post("/lemonade/download")
def lemonade_download(req: LemonadeDownloadRequest):
    """
    Start downloading one variant. Lemonade owns the download, so it keeps
    going if the page, the browser or Persona closes. Answers the job.
    """
    try:
        job = persona_lemonade_downloads.start_download(req.checkpoint, req.source, req.variant)
    except persona_lemonade_downloads.LemonadeError as problem:
        raise lemonade_failed(problem)

    emit("log", "Lemonade: downloading " + job["model_name"] + " from " + req.source)
    return job


@app.get("/lemonade/downloads")
def lemonade_downloads():
    """Every download Lemonade is keeping, so the page can rebuild its list after a reload."""
    try:
        return persona_lemonade_downloads.downloads()
    except persona_lemonade_downloads.LemonadeError as problem:
        raise lemonade_failed(problem)


@app.post("/lemonade/downloads/control")
def lemonade_download_control(req: LemonadeControlRequest):
    """
    Pause, resume, cancel or remove one download. Cancel also deletes the
    partial file; resume carries on from it.
    """
    # A model download's job id is "model:" and the model's name.
    model_name = req.job_id.removeprefix("model:")

    try:
        if req.action == "pause":
            return persona_lemonade_downloads.pause(req.job_id)

        if req.action == "resume":
            return persona_lemonade_downloads.resume(model_name)

        if req.action == "cancel":
            answer = persona_lemonade_downloads.cancel(req.job_id)
            emit("log", "Lemonade: cancelled downloading " + model_name)
            return answer

        if req.action == "remove":
            return persona_lemonade_downloads.remove(req.job_id)

    except persona_lemonade_downloads.LemonadeError as problem:
        raise lemonade_failed(problem)

    raise HTTPException(status_code=400, detail="Unknown download action: " + req.action)


@app.post("/persona/{persona_name}/settings")
def set_persona_settings(persona_name: str, req: PersonaSettingsRequest):
    """
    The Personas tab's Apply: set one persona's provider and model, and
    keep them in state.json. The next reply uses them.

    The model travels in the request body, not the URL, because model
    names like "google/gemini-2.0-flash-001" contain slashes.

    A model missing from the provider's saved list is still set (the list
    may be older than the model), but the answer says so: "in_list" is
    False. It is None when the provider has no saved list.
    """
    if persona_name not in state.personas:
        raise HTTPException(status_code=404, detail="Unknown persona: " + persona_name)

    if req.provider not in DEFAULT_MODELS:
        raise HTTPException(status_code=404, detail="Unknown provider: " + req.provider)

    return apply_persona_settings(persona_name, req.provider, req.model)


def apply_persona_settings(persona_name: str, provider: str, model: str) -> dict:
    """
    Set one persona's provider and model ("" = the provider's default) and
    keep them in state.json. Used by the Personas tab's Apply and by the
    missing-model alert's Use button. Returns the route's answer (see
    set_persona_settings).
    """
    model = model.strip()

    persona = state.personas[persona_name]
    persona.provider = provider
    persona.model    = model or None
    save_persona_settings(state, persona_name)

    shown_model = model or "default model"
    text = (display_name(persona_name) + " now uses "
            + PROVIDER_NAMES.get(provider, provider) + ", " + shown_model)
    print(text)
    emit("log", text, error=False)

    # Moving a persona in the room onto a local model server may clash
    # with another persona's server: same warning as joining the room.
    if persona_name in state.loaded_personas:
        warn_local_server_conflict(persona_name)

    models  = load_list(provider)
    in_list = None
    if models is not None and model:
        in_list = model in models

    return {
        "provider": persona.provider,
        "model":    persona.model,
        "in_list":  in_list,
    }


def local_server_conflict(persona_name: str) -> str:
    """
    If this persona's model server runs on this machine (LOCAL_MODEL_SERVERS)
    and another persona in the room uses a different one, a sentence saying
    so; otherwise "". Both servers would hold a model in the one memory pool
    the CPU, GPU and NPU share, which can run the machine out of memory.
    """
    provider = state.personas[persona_name].provider
    if provider not in LOCAL_MODEL_SERVERS:
        return ""

    for other in state.loaded_personas:
        other_provider = state.personas[other].provider

        if other == persona_name or other_provider not in LOCAL_MODEL_SERVERS:
            continue

        if other_provider != provider:
            return (display_name(persona_name) + " needs "
                    + PROVIDER_NAMES.get(provider, provider) + ", but "
                    + display_name(other) + " is using "
                    + PROVIDER_NAMES.get(other_provider, other_provider)
                    + ". Both run on this machine and share its memory, "
                    + "so one of them should leave the room.")

    return ""


def warn_local_server_conflict(persona_name: str) -> None:
    """Say local_server_conflict()'s sentence, if there is one: a red Trace line, and System speaking it."""
    text = local_server_conflict(persona_name)
    if not text:
        return

    print("local model servers: " + text)
    emit("log", "local model servers: " + text, error=True)
    say_summary(text)


@app.post("/persona/{persona_name}/load")
def load_persona(persona_name: str):
    """Bring a persona into the chat room, so it hears input and may reply."""
    if persona_name not in state.personas:
        raise HTTPException(status_code=404, detail="Unknown persona: " + persona_name)

    if persona_name not in state.loaded_personas:
        state.loaded_personas.append(persona_name)
        save_roster(state)

    emit("roster", "", loaded_personas=state.loaded_personas)
    print(f"persona {persona_name} joined the chat")

    # Warning only, for now: the persona still comes in (see
    # notes/2026-12-22-local-model-servers.md).
    warn_local_server_conflict(persona_name)

    return {"loaded_personas": state.loaded_personas}


@app.post("/persona/{persona_name}/unload")
def unload_persona(persona_name: str):
    """Remove a persona from the chat room. Its earlier bubbles stay on screen."""
    if persona_name not in state.personas:
        raise HTTPException(status_code=404, detail="Unknown persona: " + persona_name)

    if persona_name in state.loaded_personas:
        state.loaded_personas.remove(persona_name)
        save_roster(state)

    leave_conversation(persona_name, display_name(persona_name) + " left the room")

    emit("roster", "", loaded_personas=state.loaded_personas)
    print(f"persona {persona_name} left the chat")
    return {"loaded_personas": state.loaded_personas}


@app.get("/logs/recent")
def logs_recent():
    """The most recent service log lines, oldest first, for a page that just opened."""
    return list(recent_lines)


@app.post("/think")
def think(req: ThinkRequest):
    """Send text directly to the active persona's LLM. No dispatch, no speech."""
    persona = state.personas[state.active_persona]
    messages = [{"role": "user", "content": req.text}]
    return {"text": llm(persona, persona_prompt(state.active_persona), messages)}


@app.post("/memory/mem0/{setting}")
def set_mem0(setting: str):
    """
    Turn mem0 on or off ("on" / "off"), from the Settings tab's mem0 box.
    Replay of recent exchanges stays on either way. Refuses to turn on
    without an API key, so the box can't look ticked while doing nothing.
    """
    global MEM0_ON

    if setting not in ("on", "off"):
        raise HTTPException(status_code=400, detail="mem0 setting must be on or off")

    if setting == "on" and not persona_memory.mem0_key():
        emit("log", "mem0 not turned on: no MEM0_API_KEY in .env")
        raise HTTPException(status_code=400, detail="no MEM0_API_KEY in .env")

    MEM0_ON = setting == "on"
    print(f"mem0 → {setting}")
    emit("log", "mem0 " + setting)
    return {"mem0": MEM0_ON}


def show_memory_record(kind: str, persona_name: str, details: dict) -> dict:
    """
    Keep a mem0 search or save for the Memory window, tell listening pages
    about it with a short "memory" notice, and return the record.
    """
    record = persona_memory_window.add_record("mem0", kind, display_name(persona_name), details)
    emit("memory", persona_memory_window.notice_text(record),
         id=record["id"], error=bool(record.get("error")))
    return record


def mem0_agent_id(persona_name: str) -> str:
    """
    The persona's own ID in mem0: its display name in lower case, the same
    rule as its prompt folder. Sal is "sal", not her state.json key.
    """
    return display_name(persona_name).lower()


def save_to_mem0(persona_name: str, text: str, reply: str) -> None:
    """
    Hand one exchange to mem0, then follow it until mem0 has decided what
    to keep. The Memory window sees the save at once, as pending, and again
    when the decision is in. Runs in its own thread.
    """
    save = {
        "said":      text,
        "reply":     reply,
        "status":    "PENDING",
        "decisions": [],
        "seconds":   0.0,
    }
    save.update(persona_memory.mem0_save(text, reply, mem0_agent_id(persona_name)))

    if save["error"]:
        save["status"] = "FAILED"

    record = show_memory_record("save", persona_name, save)

    if not save["event_id"]:
        return

    outcome = persona_memory.mem0_follow(save["event_id"])
    record  = persona_memory_window.update_record(record["id"], outcome)

    if record:
        emit("memory", persona_memory_window.notice_text(record),
             id=record["id"], error=bool(record.get("error")))


@app.get("/memory/recent")
def memory_recent():
    """Every kept mem0 search and save, newest first, for the Memory window."""
    return persona_memory_window.recent_records()


# Must come before /memory/{record_id}, or "all" would be taken for a record id.
@app.get("/memory/all")
def memory_all():
    """
    Everything mem0 holds for the owner, for the Memory window's "All
    memories" view. Read-only, and works with mem0 switched off; each
    call asks mem0 afresh.
    """
    return persona_memory.mem0_list_all()


@app.get("/memory/{record_id}")
def memory_record(record_id: int):
    """One kept mem0 search or save, by id; 404 if it has been forgotten."""
    record = persona_memory_window.find_record(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="no such memory record")

    return record


# ─── Pop-up Alerts ────────────────────────────────────────────────────────────

def alert_notice(alert: dict) -> str:
    """One line for the Trace tab about an alert, e.g. "Sal sent alert 3: Turtles!"."""
    heading = alert["title"] or alert["message"]

    if alert["state"] == "answered":
        return alert["persona"] + "'s alert " + str(alert["id"]) + " answered: " + alert["answer"]

    if alert["state"] == "closed":
        return (alert["persona"] + "'s alert " + str(alert["id"]) + " closed: timer "
                + str(alert["timer"]) + " was cancelled")

    return alert["persona"] + " sent alert " + str(alert["id"]) + ": " + heading


@app.post("/popup")
def popup(req: PopupRequest):
    """
    A persona's alert for the owner: kept and saved, a desktop
    notification sent, and the persona's alert window brought forward.
    Returns at once, without waiting for the window: the persona's reply
    may be waiting on this call (see persona_popup.py).
    """
    timer_id = timer_in_turn.get(req.persona, 0)
    return send_alert(req.persona, req.title, req.message, req.buttons, timer_id=timer_id)


def send_alert(persona: str, title: str, message: str, buttons: list[str],
               actions: dict | None = None, timer_id: int = 0) -> dict:
    """
    Keep an alert from this persona (its display name, e.g. "Sal"), send a
    desktop notification, note it in TRACE, and bring its alert window
    forward. actions and timer_id: see persona_popup.add_alert(). Returns
    the alert.
    """
    alert = persona_popup.add_alert(persona, title, message, buttons, actions, timer_id)

    persona_popup.notify(alert)
    emit("popup", alert_notice(alert), persona=alert["persona"], error=False)

    threading.Thread(target=persona_popup.show_window,
                     args=(alert["persona"], CHAT_WINDOW_TITLE), daemon=True).start()

    return alert


@app.post("/research/show")
def research_show(req: ResearchShowRequest):
    """
    A persona shows the owner one of its research results in full, in its
    "Research from Sal" window (see persona_research_window.py). 404 if
    the persona has no such research.
    """
    name = persona_research_window.choose(req.persona, req.file)
    if not name:
        raise HTTPException(status_code=404, detail="no such research to show")

    emit("research", req.persona + " shows research: " + name, persona=req.persona, error=False)

    threading.Thread(target=persona_research_window.show_window,
                     args=(req.persona, CHAT_WINDOW_TITLE), daemon=True).start()

    return {"name": name}


@app.get("/research/shown/{persona}")
def research_shown(persona: str):
    """The research this persona is showing, for its research window: {"name", "text"}."""
    return persona_research_window.shown_research(persona)


@app.post("/open_link")
def open_link(req: LinkRequest):
    """
    Open a link in the owner's own browser and bring it forward. Returns
    {"opened", "problem"} (see persona_research_window.open_link); the
    open_source tool passes the problem on to the persona.
    """
    return persona_research_window.open_link(req.url)


@app.get("/popup/{persona}")
def popup_open(persona: str):
    """This persona's open alerts, newest first, for its alert window."""
    return persona_popup.open_alerts(persona)


@app.post("/popup/answer/{alert_id}")
def popup_answer(alert_id: int, req: PopupAnswer):
    """
    The owner pressed one of an alert's buttons. The alert is marked
    answered; when the persona has no open alerts left, its window closes.
    Then the persona hears the answer and replies, in the background, so
    the window doesn't wait for it.
    404 if the alert isn't open, or the button isn't one of its own.
    """
    alert = persona_popup.answer_alert(alert_id, req.button)
    if alert is None:
        raise HTTPException(status_code=404, detail="no such open alert, or no such button")

    emit("popup", alert_notice(alert), persona=alert["persona"], error=False)

    if not persona_popup.open_alerts(alert["persona"]):
        persona_popup.close_window(alert["persona"])

    # System's alerts carry their own actions; a persona's alert is
    # answered by the persona.
    if alert.get("actions"):
        threading.Thread(target=do_alert_action, args=(alert,), daemon=True).start()
    else:
        threading.Thread(target=deliver_alert_answer, args=(alert,), daemon=True).start()

    return alert


def do_alert_action(alert: dict) -> None:
    """
    Carry out what the pressed button of a hub-sent alert stands for (see
    persona_popup.add_alert()). A button with no action, such as Okay,
    only closed the alert.

    "set_model": give a persona a provider and model, as Apply would.
    "show_personas": bring the chat window forward on its Personas tab,
    with that persona picked.
    """
    action = alert["actions"].get(alert["answer"])
    if action is None:
        return

    pname = action["persona"]
    if pname not in state.personas:
        print("alert " + str(alert["id"]) + ": no persona " + pname)
        return

    if action["kind"] == "set_model":
        apply_persona_settings(pname, action["provider"], action["model"])
    elif action["kind"] == "show_personas":
        raise_chat_window()
        emit("show_personas", "", persona=pname)


def timer_notice(timer: dict) -> str:
    """One line about a timer for the Trace tab, e.g. "Sal's timer 7 fired: Remind the owner ..."."""
    text = timer["persona"] + "'s timer " + str(timer["id"]) + " " + timer["state"]

    if timer["state"] == "waiting":
        text = text + ", due " + persona_timers.when_text(persona_timers.due_moment(timer))

    return text + ": " + timer["note"]


def rearm_wake() -> None:
    """
    Point the systemd wake-up at the soonest timer that should start
    Persona if it's stopped (see persona_wake.py). Called whenever the
    timers change: at startup, and after each set, cancel and fire.
    """
    try:
        print(persona_wake.arm(persona_timers.every_waiting_timer()))
    except Exception as err:
        print("wake-up: couldn't set it: " + str(err))


def timer_fired(timer: dict) -> None:
    """
    The checker found a timer due: note it in hub.log and Trace, then hand
    it to its persona as a turn of its own (see deliver_timer). In its own
    thread, so a slow reply can't hold up the checker's other timers.
    """
    text = timer["persona"] + "'s timer " + str(timer["id"]) + " fired"
    if timer["late_seconds"]:
        text = text + ", " + persona_timers.duration_text(timer["late_seconds"]) + " late"
    text = text + ": " + timer["note"]

    print(text)
    emit("timer", text, persona=timer["persona"], error=False)

    rearm_wake()

    threading.Thread(target=deliver_timer, args=(timer,), daemon=True).start()


# The timer each persona is answering right now, by display name, e.g.
# {"Sal": 19}: a card the persona pops up during that turn belongs to the
# timer (see persona_popup.add_alert()).
timer_in_turn = {}


def deliver_timer(timer: dict) -> None:
    """
    Give a fired timer to the persona that set it. The chat shows its note
    in a bubble from "⏰ Sal's timer 7"; the persona hears the whole fired
    message and decides whether to speak, pop up an alert, or stay quiet.
    """
    pname = persona_key(timer["persona"])
    if pname is None:
        print("timer " + str(timer["id"]) + ": no persona named " + timer["persona"])
        return

    speaker = "⏰ " + timer["persona"] + "'s timer " + str(timer["id"])
    message = persona_timers.fired_message(timer)

    timer_in_turn[timer["persona"]] = timer["id"]
    try:
        reply = deliver_to_persona(pname, timer["note"], message, speaker=speaker, timer_turn=True)
    finally:
        timer_in_turn.pop(timer["persona"], None)

    # The persona's model couldn't answer (its server down, a key refused):
    # reply_failed() has said so, but the reminder itself must still reach
    # the owner, so the hub shows the note as an alert without a model.
    if reply is None:
        timer_failed_alert(timer)


def timer_failed_alert(timer: dict) -> None:
    """
    Show a fired timer's note as an alert from its persona, written by the
    hub with fixed words, for when the persona's model couldn't answer.
    Like any open alert it is announced again every 5 minutes until the
    owner answers it (see persona_popup.py).
    """
    message = (timer["note"] + "\n\n(" + timer["persona"] + "'s model couldn't answer, "
               + "so this is the reminder exactly as it was set: timer "
               + str(timer["id"]) + ".)")

    alert = persona_popup.add_alert(timer["persona"], "⏰ Reminder", message, ["Okay"],
                                    timer_id=timer["id"])
    print("timer " + str(timer["id"]) + ": the persona couldn't answer; shown as alert " + str(alert["id"]))

    persona_popup.notify(alert)
    emit("popup", alert_notice(alert), persona=alert["persona"], error=False)
    persona_popup.show_window(alert["persona"], CHAT_WINDOW_TITLE)


@app.post("/timers")
def timer_set(req: TimerRequest):
    """
    Set a timer for a persona. 400, with a message the persona can read,
    if the time is missing, unreadable or already past.
    """
    try:
        timer = persona_timers.add_timer(req.persona, req.note, req.at, req.in_minutes, req.repeat_minutes)
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err))

    emit("timer", timer_notice(timer), persona=timer["persona"], error=False)
    rearm_wake()
    return timer


@app.get("/timers/{persona}")
def timer_list(persona: str):
    """This persona's waiting timers, soonest first."""
    return persona_timers.waiting_timers(persona)


@app.post("/timers/cancel/{timer_id}")
def timer_cancel(timer_id: int):
    """
    Cancel a waiting timer, and close the cards it already sent, so a
    cancelled reminder stops bringing its window back. 404 if there is no
    such waiting timer.
    """
    timer = persona_timers.cancel_timer(timer_id)
    if timer is None:
        raise HTTPException(status_code=404, detail="no such waiting timer")

    emit("timer", timer_notice(timer), persona=timer["persona"], error=False)

    closed = persona_popup.close_timer_alerts(timer_id)
    for alert in closed:
        emit("popup", alert_notice(alert), persona=alert["persona"], error=False)

    if closed and not persona_popup.open_alerts(timer["persona"]):
        persona_popup.close_window(timer["persona"])
    rearm_wake()
    return timer


@app.post("/research/{depth}")
def set_research_depth(depth: str):
    """
    Set how deep the personas' research goes, from the Settings tab:
    "auto" (each persona chooses, quick or normal), or one of the depths in
    RESEARCH_PRESETS for every research call until changed. Back to "auto"
    at every hub start.
    """
    global RESEARCH_DEPTH

    if depth != "auto" and depth not in RESEARCH_PRESETS:
        raise HTTPException(status_code=400, detail="unknown research depth: " + depth)

    RESEARCH_DEPTH = depth
    print(f"research depth → {depth}")
    emit("log", "research depth " + depth)
    return {"research_depth": RESEARCH_DEPTH}


@app.post("/mode/{mode}")
def set_mode(mode: str):
    """Switch between 'named' (wake-word required) and 'open' (always listening) modes."""
    global MODE
    if mode not in {"open", "named"}:
        return {"error": f"unknown mode {mode!r}"}
    MODE = mode
    print(f"mode → {mode}")

    # In open mode everyone answers, so a conversation means nothing there.
    if mode == "open":
        end_conversation("room switched to open mode")

    return {"mode": MODE}


@app.post("/mute/{setting}")
def set_mute(setting: str):
    """
    Mute or unmute voice input. Muted voice input is ignored before it
    reaches dispatch, so it never triggers an LLM response or speech.
    Typed input (the chat box, the Test button) always goes through.

    The hub is the one place mute is kept. Every change is announced as a
    "mute" event ("on" or "off"), so the chat page and the LED ring always
    show the hub's real setting rather than their own guess.
    """
    global MUTED
    if setting not in {"on", "off"}:
        return {"error": f"unknown mute setting {setting!r}"}
    MUTED = (setting == "on")
    print(f"muted → {MUTED}")

    emit("mute", setting)
    return {"muted": MUTED}


@app.post("/mic_level/{value}")
def mic_level(value: float):
    """Relay a raw microphone brightness reading (0..1) from the speech-input
    service to the chat UI, where it drives the HEARING label's flicker."""
    emit_mic_level(value)
    return {"ok": True}


@app.post("/recording_start")
def recording_start():
    """Relay the STT recorder's VAD signal that real speech has begun, so the
    LED ring can leave DOA hunting and show it's actively listening. Also notes
    whether a persona was talking as it began, so its transcript can be judged."""
    global recording_heard_persona, recording_began

    just_stopped = time.time() - last_spoke < SELF_HEAR_MARGIN
    recording_heard_persona = speaking or just_stopped
    recording_began         = time.time()

    emit("recording_start", "")
    return {"ok": True}


@app.post("/recording_stop")
def recording_stop():
    """Relay the matching VAD signal that speech has ended, whether or not a
    transcript follows -- lets the LED ring fall back to DOA hunting even if
    the speech didn't turn into a transcribed "heard" event. The transcript that
    follows belongs to this recording, so its self-hear verdict is handed on."""
    global finished_heard_persona, finished_began

    finished_heard_persona = recording_heard_persona
    finished_began         = recording_began

    emit("recording_stop", "")
    return {"ok": True}


@app.post("/tool_call/{name}")
def tool_call(name: str):
    """Relay persona_llm.py's signal that it's about to run a tool call, so
    the LED ring and chat UI can show that the wait includes a tool, not
    just the model thinking."""
    emit("tool_call", name)
    return {"ok": True}


@app.post("/tool_result")
def tool_result(report: ToolResult):
    """Keep a copy of what a tool returned, for the data window. Only a
    one-line notice goes over the event stream; the window fetches the rest."""
    record = persona_data_window.add_record(
        report.persona, report.question, report.tool, report.arguments, report.result, report.data,
    )

    emit("tool_result", persona_data_window.notice_text(record), id=record["id"], error=False)
    return {"ok": True}


@app.get("/data/recent")
def data_recent():
    """Every kept tool result, newest first, for the data window to show when it opens."""
    return persona_data_window.recent_records()


@app.get("/data/{record_id}")
def data_record(record_id: int):
    """One kept tool result, fetched by the data window when a notice for it arrives."""
    record = persona_data_window.find_record(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="no such tool result (forgotten, or the hub restarted)")

    return record


@app.post("/turn")
def turn(report: Turn):
    """Keep a whole turn for the Backstage window. Only a one-line notice
    goes over the event stream; the window fetches the rest."""
    kept = persona_backstage.add_turn(report.persona, report.provider, report.model, report.steps, report.cost)

    emit("turn", persona_backstage.notice_text(kept), id=kept["id"], error=False)
    return {"ok": True}


@app.get("/backstage/recent")
def backstage_recent():
    """Every kept turn, newest first, for the Backstage window to show when it opens."""
    return persona_backstage.recent_turns()


@app.get("/backstage/{turn_id}")
def backstage_turn(turn_id: int):
    """One kept turn, fetched by the Backstage window when a notice for it arrives."""
    kept = persona_backstage.find_turn(turn_id)
    if kept is None:
        raise HTTPException(status_code=404, detail="no such turn (forgotten, or the hub restarted)")

    return kept


@app.post("/playback_start")
def playback_start():
    """Relay persona_speech_output.py's signal that rendered audio has
    started actually playing, as distinct from persona_turn (text is ready,
    but Chatterbox hasn't rendered it yet) -- the two can be many seconds
    apart on a long reply."""
    global playing
    playing = True
    emit("playback_start", "")
    return {"ok": True}


@app.post("/model/{model:path}")
def set_model(model: str):
    """
    Update the model for the active persona (the Settings tab).

    ":path" lets the model name contain slashes, as every OpenRouter name
    does ("google/gemini-3.5-flash"); without it such a name is a 404.
    """
    persona = state.personas[state.active_persona]
    persona.model = model
    save(state)
    print(f"active persona {state.active_persona} model → {model}")
    return {"active_persona": state.active_persona, "model": model}


@app.post("/provider/{provider}")
def set_provider(provider: str):
    """Update the provider for the active persona."""
    persona = state.personas[state.active_persona]
    persona.provider = provider
    save(state)
    print(f"active persona {state.active_persona} provider → {provider}")
    return {"active_persona": state.active_persona, "provider": provider}


@app.post("/voice/{persona_name}")
async def set_voice(persona_name: str, request: Request, name: str = ""):
    """
    Swap a persona's voice sample for the wav file in the request body.

    The optional "name" query parameter is the file's original name; its stem
    is shown on the bubble and kept in the saved copy's name (see
    dropped_file_name).

    The persona is not told: its next spoken reply simply comes out in the
    new voice. Gets its own voice profile, so other personas sharing the
    "default" voice are unaffected.
    """
    if persona_name not in state.personas:
        raise HTTPException(status_code=404, detail="Unknown persona: " + persona_name)

    body = await request.body()
    if body[:4] != b"RIFF":
        raise HTTPException(status_code=400, detail="Not a wav file")

    if len(body) > MAX_VOICE_BYTES:
        megabytes = len(body) / 1_000_000
        limit     = MAX_VOICE_BYTES / 1_000_000
        raise HTTPException(status_code=413,
                            detail=f"Voice sample is {megabytes:.0f} MB; the limit is {limit:.0f} MB")

    DROPPED_VOICE_DIR.mkdir(parents=True, exist_ok=True)
    file_name = dropped_file_name(persona_name, "voice", name, ".wav")
    (DROPPED_VOICE_DIR / file_name).write_bytes(body)

    saved_path = DROPPED_PREFIX + "voices/" + file_name

    persona = state.personas[persona_name]
    old     = state.voices.get(persona.voice, state.voices["default"])
    state.voices[persona_name] = VoiceProfile(
        name        = persona_name,
        sample_file = saved_path,
        speed       = old.speed,
        label       = Path(name).stem,
    )
    persona.voice = persona_name
    save(state)

    print(f"persona {persona_name} voice → {saved_path}")
    return {"persona": persona_name, "sample_file": saved_path}


def assign_preset_voice(persona_name: str, preset: str) -> None:
    """
    Give a persona one of PocketTTS's built-in voices, or a Kokoro voice
    written "kokoro:af_bella=0.6,am_adam=0.4", and save.

    Like a voice drop, the persona gets its own voice profile, so other
    personas sharing the "default" voice are unaffected. Raises ValueError
    with a plain message if the persona or the preset is unknown.
    """
    if persona_name not in state.personas:
        raise ValueError("Unknown persona: " + persona_name)

    is_kokoro = preset.startswith("kokoro:")

    if not is_kokoro and preset not in PRESET_VOICES:
        raise ValueError("Unknown preset voice: " + preset + ". Choices: " + ", ".join(PRESET_VOICES) + ", or kokoro:<voice>=<weight>,...")

    persona = state.personas[persona_name]
    old     = state.voices.get(persona.voice, state.voices["default"])
    state.voices[persona_name] = VoiceProfile(
        name        = persona_name,
        sample_file = preset,
        speed       = old.speed,
        label       = preset,
    )
    persona.voice = persona_name
    save(state)

    print(f"persona {persona_name} voice → preset {preset}")


def setup_command(words: list[str]) -> str:
    """
    Carry out "system persist [as] <name>" and return a line to report.

    words is the setup name, which may be several words
    ("my news" is saved as my-news). The whole state goes to a named file;
    start Persona from it with: ./persona_start.sh --setup <name>
    """
    name = clean_setup_name(" ".join(words))
    if not name:
        return "Say: system persist as, then a name for the setup."

    path = save_setup(state, name)
    print("setup written to " + str(path))
    return "Saved setup " + name


def voice_command(words: list[str]) -> str:
    """
    Carry out "system voice <persona> <preset>" and return a line to report.

    words is what follows "system voice": the persona name, then the preset
    name, which may be several words ("bill boerst" is bill_boerst).
    """
    if len(words) < 2:
        return "Say: system voice, a persona name, then a voice name."

    persona_name = words[0]
    preset       = "_".join(words[1:])

    try:
        assign_preset_voice(persona_name, preset)
    except ValueError as problem:
        return str(problem)

    return persona_name + " now uses the " + preset + " voice"


@app.post("/voice_preset/{persona_name}/{preset}")
def save_voice_preset(persona_name: str, preset: str):
    """Give a persona one of PocketTTS's built-in voices (see PRESET_VOICES). Takes effect on its next spoken reply."""
    try:
        assign_preset_voice(persona_name, preset)
    except ValueError as problem:
        raise HTTPException(status_code=400, detail=str(problem))

    return {"persona": persona_name, "preset": preset}


@app.post("/font/{persona_name}")
async def save_font(persona_name: str, request: Request, name: str = ""):
    """
    Keep a copy of a font file dropped onto a persona's bubble.

    Files the font under DROPPED_FONT_DIR (named by dropped_file_name) and records
    the path on the persona. Like a voice drop it lives in memory until
    saved, but unlike a voice drop it is not saved here: say "system persist".
    """
    if persona_name not in state.personas:
        raise HTTPException(status_code=404, detail="Unknown persona: " + persona_name)

    body      = await request.body()
    extension = FONT_SIGNATURES.get(body[:4])
    if extension is None:
        raise HTTPException(status_code=400, detail="Not a font file")

    DROPPED_FONT_DIR.mkdir(parents=True, exist_ok=True)
    file_name = dropped_file_name(persona_name, "font", name, extension)
    (DROPPED_FONT_DIR / file_name).write_bytes(body)

    saved_path = DROPPED_PREFIX + "fonts/" + file_name
    state.personas[persona_name].font = saved_path

    print(f"persona {persona_name} font → {saved_path}")
    return {"persona": persona_name, "saved_file": saved_path}


@app.post("/stop")
def stop():
    """Interrupt current speech output."""
    if SPEECH_INSTALLED:
        httpx.post(f"{SPEECH_OUTPUT_URL}/stop", timeout=5.0).raise_for_status()

    return {"ok": True}


@app.post("/trigger_test")
def trigger_test():
    """Ask the speech input service to feed the test audio file."""
    try:
        r = httpx.post(f"{SPEECH_INPUT_URL}/test", timeout=10.0)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return {"error": str(e)}


@app.post("/run_script/{name}")
def run_script(name: str):
    """Run one of the named scripts in persona_scripts.SCRIPTS and stream its output as plain text. Speaks any SAY: line it prints once it finishes."""
    if name not in SCRIPTS:
        raise HTTPException(status_code=404, detail="no such script: " + name)

    return StreamingResponse(script_output(name, say_summary), media_type="text/plain")


def run_shutdown():
    """Actually stop every Persona service. Runs once the grace period elapses."""
    print(f"no reconnect within {SHUTDOWN_GRACE}s -- shutting down")
    subprocess.Popen(["/bin/bash", "./persona_shutdown.sh"])


@app.post("/shutdown")
def shutdown():
    """
    Queue a shutdown after SHUTDOWN_GRACE seconds. The chat window's unload
    handler calls this on both a page reload and a real window close -- a
    reload reconnects to /events almost immediately and cancels this timer,
    so only a real close (no reconnect) ends up stopping the services.
    """
    global shutdown_timer
    print(f"shutdown requested, waiting {SHUTDOWN_GRACE}s for a reload to cancel it")
    shutdown_timer = threading.Timer(SHUTDOWN_GRACE, run_shutdown)
    shutdown_timer.start()
    return {"ok": True}


def is_quiet(response: str) -> bool:
    """True if a reply is the persona's choice to say nothing: QUIET_REPLY, in any case, perhaps with more after it."""
    return response.strip().lower().startswith(QUIET_REPLY)


def reply_as(pname: str, text: str, timer_turn: bool = False) -> str:
    """
    One persona's whole reply to one input: replay of its earlier
    exchanges, mem0 memories, what it overheard and the time in its
    prompt; the model call; then remembering, overhearing, saving to mem0
    and speaking. Returns the reply text ("" if the model said nothing),
    or None if the model call failed (see reply_failed()).
    Who replies is decided before this, by dispatch() or by a delivery
    straight to one persona.

    A timer_turn is the persona's own timer firing, not the owner
    speaking. It may answer [quiet], which is kept in its replay but not
    spoken (and "" is returned). Either way it isn't overheard or saved
    to mem0: both would file the timer's text as the owner's words.
    """
    persona = state.personas[pname]

    emit("inference", "")

    # The persona hears its earlier exchanges again, then the new input.
    messages = persona_memory.messages_for(pname, text)
    print(f"[{pname}] replaying {len(messages) - 1} earlier messages")

    # With mem0 on, the memories closest to the input join the system
    # prompt. Echo never calls a model, so it has no use for them.
    use_mem0      = MEM0_ON and persona.provider != "echo"
    system_prompt = persona_prompt(pname)

    if use_mem0:
        search_text   = persona_memory.without_name(text, persona.wake_words)
        search        = persona_memory.mem0_search(search_text, mem0_agent_id(pname))
        system_prompt = system_prompt + persona_memory.memories_block(search["hits"])
        show_memory_record("search", pname, search)

    # What this persona overheard others say goes last.
    overheard_count = persona_memory.overheard_kept(pname)
    if overheard_count:
        print(f"[{pname}] overheard {overheard_count} exchange(s)")
        system_prompt = system_prompt + persona_memory.overheard_block(pname)

    # Its research: the newest result in full, older ones by file name.
    if "research" in persona.tools:
        system_prompt = system_prompt + persona_research_files.research_block(display_name(pname))

    # Every persona knows the date and time; it's part of the harness.
    # It goes at the very end, so the unchanging start of the prompt
    # can still be cached by remote providers.
    system_prompt = system_prompt + persona_prompts.time_line()

    depth = research_depth_for(text)
    if depth != "auto":
        print(f"[{pname}] research depth for this reply: {depth}")

    # Time LLM inference
    llm_start = time.time()

    try:
        response = llm(persona, system_prompt, messages, depth)
    except httpx.HTTPError as problem:
        reply_failed(pname, text, problem)
        return None

    llm_duration = time.time() - llm_start

    persona_memory.remember_exchange(pname, text, response)

    if timer_turn:
        if is_quiet(response):
            print(f"[{pname}] > [quiet] (timer; LLM: {llm_duration:.2f}s)")
            return ""

        print(f"[{pname}] > {response} (timer; LLM: {llm_duration:.2f}s)")
        say(pname, response)
        return response

    # Everyone else in the room overhears the exchange.
    # Each one gets a line in hub.log and the Trace tab.
    listeners = [name for name in state.loaded_personas if name != pname]
    heard_by  = persona_memory.overhear(listeners, text, display_name(pname), response)

    for listener in heard_by:
        kept = persona_memory.overheard_kept(listener)
        line = (display_name(listener) + " overheard " + display_name(pname)
                + " (" + str(kept) + " kept)")
        print(line)
        emit("log", line)

    if use_mem0 and response.strip():
        threading.Thread(target=save_to_mem0,
                         args=(pname, text, response), daemon=True).start()

    if response:
        print(f"[{pname}] > {response} (LLM: {llm_duration:.2f}s)")
        say(pname, response)
    return response


def reply_failed(pname: str, text: str, problem: httpx.HTTPError) -> None:
    """
    A persona's model call failed, so it can't speak for itself. Say so
    in every way the owner might notice: a red Trace line with the full
    reason, System speaking a short line with the full reason in its
    bubble (fixed words: no model is needed), and the window raised.

    Then the failure goes into the persona's own history as its reply,
    so on its next working turn it knows what happened.
    """
    name         = display_name(pname)
    short, full  = failure_lines(problem)
    spoken       = name + " couldn't answer: " + short + "."
    shown        = spoken + " Details: " + full

    print(f"[{pname}] reply failed: {full}")
    emit("log", name + " couldn't reply: " + full, error=True)

    say(SUMMARY_SPEAKER, spoken, shown=shown)
    announce_bubble("System", spoken)

    note = "(I couldn't answer this. My model call failed: " + full[:300] + ")"
    persona_memory.remember_exchange(pname, text, note)


def failure_lines(problem: httpx.HTTPError) -> tuple[str, str]:
    """
    Two descriptions of why the LLM service call failed: a short one to
    speak ("the OpenRouter key was refused") and the full one for Trace and
    the bubble. The LLM service's 502 says which provider failed and how
    (see ask_model in persona_llm.py); anything else is described here.
    """
    if isinstance(problem, httpx.TimeoutException):
        return "no reply came in time", "no reply within the time limit (" + type(problem).__name__ + ")"

    if not isinstance(problem, httpx.HTTPStatusError):
        return "the LLM service isn't answering", "the LLM service didn't answer (" + type(problem).__name__ + ")"

    try:
        detail = problem.response.json()["detail"]
    except Exception:
        detail = None

    if not isinstance(detail, dict):
        status = str(problem.response.status_code)
        said   = str(detail) if detail else problem.response.text[:200]
        return "the LLM service gave an error", "the LLM service answered " + status + ": " + said

    provider = detail["provider"]
    full     = provider + ": " + detail["text"]

    if detail["kind"] == "key_refused":
        return "the " + provider + " key was refused", full

    if detail["kind"] == "refused":
        return provider + " refused the request", full

    return provider + " didn't answer", full


def deliver_to_persona(pname: str, shown: str, text: str, speaker: str = "you", timer_turn: bool = False) -> str | None:
    """
    Input for one persona only, from the hub rather than the owner's
    speech or typing: no wake words, named mode or mute. Used for the
    owner's answers to alerts, and for the persona's own timers.

    The persona comes into the room if it isn't there. The chat shows
    shown in a bubble from speaker; the persona gets text, which may say
    more. Waits its turn if personas are already replying.

    An alert answer starts a conversation with the persona at once, as if
    the owner had named it. A timer_turn starts one only if the persona
    says something: a [quiet] answer leaves the room as it was.
    """
    global replying

    if pname not in state.loaded_personas:
        load_persona(pname)

    if not timer_turn:
        start_conversation(pname)

    emit("user_turn", shown, speaker=speaker)

    with reply_lock:
        replying = True

        try:
            reply = reply_as(pname, text, timer_turn=timer_turn)
        finally:
            replying = False
            if not timer_turn:
                restart_conversation_clock()

        if timer_turn and reply:
            start_conversation(pname)

    speech_finished()
    return reply


def deliver_alert_answer(alert: dict) -> None:
    """
    Tell the persona which button the owner pressed on its alert, as if
    the owner had said the word. The chat shows just the word; the persona
    also hears which alert it answers, since it may have several open.
    """
    pname = persona_key(alert["persona"])
    if pname is None:
        print("alert " + str(alert["id"]) + ": no persona named " + alert["persona"])
        return

    about = alert["message"]
    if alert["title"]:
        about = alert["title"] + ": " + alert["message"]

    text = (alert["answer"] + " (my answer to your alert, sent " + alert["sent_text"]
            + ": \"" + about + "\")")

    deliver_to_persona(pname, alert["answer"], text)


@app.post("/converse")
def converse(req: ThinkRequest):
    """
    Main input endpoint. Accepts merged speech+keyboard text, dispatches to
    personas, runs LLM inference, and speaks each response in turn.
    """
    global replying

    if MUTED and not req.typed:
        # Its waiting bubble is already on screen: mark it dropped.
        if req.replayed:
            print(f"held input dropped (muted): {req.text!r}")
            emit("held_dropped", req.text)
        return {"text": ""}

    start_time = time.time()

    # Where the mic heard it from: only a label for now, nothing is blocked
    # (see persona_owner_direction.py).
    heard_from = ""
    if req.directions and not req.typed:
        heard_from = persona_owner_direction.heard_from(req.directions)
        share      = round(100 * persona_owner_direction.owner_share(req.directions))
        print(f"heard from: {heard_from or 'too few readings'} "
              f"({len(req.directions)} readings, {share}% in the owner's sector)")

    to_respond, show_bubble = dispatch(req.text, req.typed, req.replayed, heard_from)

    if not show_bubble:
        return {"text": ""}

    # Shown as a chat bubble regardless of whether any persona will answer,
    # so the owner can see what speech input heard even when nobody's named.
    # Held input got its bubble when it was heard; now it stops waiting.
    if req.replayed:
        emit("user_turn_replayed", req.text, speaker=req.speaker)
    else:
        emit("user_turn", req.text, speaker=req.speaker, direction=heard_from)
    announce_bubble(req.speaker, req.text)

    if not to_respond:
        speech_finished()
        return {"text": ""}

    responses = []

    # While the personas think and talk, the conversation's clock waits
    # (see conversation_clock_ran_out). It starts again once they are done,
    # even if a reply failed.
    with reply_lock:
        replying = True

        try:
            for pname in to_respond:
                response = reply_as(pname, req.text)
                responses.append(response)
        finally:
            replying = False
            restart_conversation_clock()

    total_duration = time.time() - start_time
    print(f"Total converse cycle: {total_duration:.2f}s")
    speech_finished()
    return {"text": "\n".join(r for r in responses if r)}


# ─── Entry Point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # The chat page holds a live-update connection open, which would make a
    # stop wait for systemd's 90-second force-kill. Give connections three
    # seconds to finish, then close them.
    uvicorn.run(app, host="127.0.0.1", port=PORT, timeout_graceful_shutdown=3)
