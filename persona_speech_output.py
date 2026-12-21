#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11,<3.12"
# dependencies = [
#    "setuptools<81",
#    "fastapi",
#    "uvicorn",
#    "httpx",
#    "numpy",
#    "torch",
#    "sounddevice",
#    "pocket-tts",
#    "kokoro>=0.9.4",
#    "transformers>=4.40",
# ]
# ///

"""Speech output service for Persona.

This service accepts text from the hub, renders it in chunks with PocketTTS
(or Kokoro, for voices written "kokoro:..."),
and plays the result through the system's default audio output. While one chunk
plays, the next is rendering, so sound starts after the first chunk's render
instead of the whole reply's.
"""

import os
import re
import threading
import time

import httpx
import numpy as np
import sounddevice as sd
import uvicorn
from fastapi import FastAPI
from pocket_tts import TTSModel
from pydantic import BaseModel

import persona_kokoro
from persona_text_chunks import split_into_chunks


# ─── Settings ────────────────────────────────────────────────────────────────

PORT                 = 8402
HUB_URL              = "http://127.0.0.1:8400"
DEFAULT_VOICE_PROMPT = "audio/bird-dream.wav"

# A reply is rendered and played in chunks of at least this many words. Lower
# starts sound sooner; higher means fewer, smoother-sounding pieces. Set it
# very high (1000) to render each reply whole. Chunking was turned off under
# Chatterbox (7eddf79) because it rendered slower than real time; PocketTTS
# renders several times faster than playback, so the next chunk is ready in time.
CHUNK_MIN_WORDS      = 4

# Seconds of silence added after every chunk except the last, so the break
# between sentences sounds like a breath. 0.0 means no added pause; PocketTTS
# ends each chunk with only a few frames of tail, which can sound too tight.
CHUNK_PAUSE          = 0.25

# Set by /stop so chunks that have not played yet are skipped. Cleared at the
# start of every reply.
stop_requested = False

# sounddevice has one shared player. When two threads close its stream at
# the same moment, PortAudio crashes (an assertion in Pa_CloseStream) or
# breaks so that playback never finishes. sd.play() and sd.stop() close the
# stream, and so does sd.wait() when it wakes up -- so sd.wait() is not used
# here at all (see wait_for_playback). The web server runs each request in
# its own thread, so:
#   - reply_lock lets only one reply play at a time; a second one waits its
#     turn instead of cutting in (seen 2026-10-12: three replies at once).
#   - player_lock is held for every call that touches the player, so no two
#     of them overlap. /stop doesn't wait for reply_lock, so it still
#     interrupts at once.
reply_lock  = threading.Lock()
player_lock = threading.Lock()


# ─── Model Loading ───────────────────────────────────────────────────────────

print("Loading PocketTTS...")
load_started = time.time()

MODEL = TTSModel.load_model()

print(f"Model loaded in {time.time() - load_started:.2f}s")

# One prepared voice state per sample file. PocketTTS's cloning setup step
# (get_state_for_audio_prompt) costs about a second, so each voice prompt is
# only prepared once and reused after that.
VOICE_STATES = {}


def voice_state_for(voice_prompt: str):
    """
    Return the prepared PocketTTS state for a voice sample, preparing it once.

    A dropped voice keeps its file name when dropped again, so a sample file
    is remembered together with the time it was last changed: a replaced
    file is prepared again instead of playing the old voice.
    """
    cache_key = voice_prompt
    if os.path.isfile(voice_prompt):
        cache_key = voice_prompt + " changed " + str(os.path.getmtime(voice_prompt))

    if cache_key not in VOICE_STATES:
        VOICE_STATES[cache_key] = MODEL.get_state_for_audio_prompt(voice_prompt)

    return VOICE_STATES[cache_key]


# ─── Web Service ─────────────────────────────────────────────────────────────

app = FastAPI()


class SpeakRequest(BaseModel):
    """Text and voice information for one speech request."""

    text: str
    voice_prompt: str = DEFAULT_VOICE_PROMPT


# A clock time, e.g. 12:23 or 3:05, perhaps followed by AM or PM.
CLOCK_TIME = r"\b(\d{1,2}):(\d{2})\b(\s*[AaPp]\.?[Mm]\.?)?"


def say_clock_time(match: re.Match) -> str:
    """
    One clock time as the voice should say it: "12:23 PM" as "12 23 PM",
    "3:05" as "3 oh 5", "2:00 PM" as "2 PM" and "2:00" as "2 o'clock".
    """
    hour   = match.group(1)
    minute = match.group(2)
    ending = match.group(3) or ""

    if minute == "00":
        if ending:
            return hour + ending
        return hour + " o'clock"

    if minute.startswith("0"):
        return hour + " oh " + minute[1] + ending

    return hour + " " + minute + ending


def spoken_clock_times(text: str) -> str:
    """
    Rewrite clock times as words before normalize_punctuation() turns
    every colon into a pause: "12,23" would be read as one number.
    """
    return re.sub(CLOCK_TIME, say_clock_time, text)


def normalize_punctuation(text: str) -> str:
    """Make generated text a little easier for the model to speak."""

    text = " ".join((text or "").split())

    if not text:
        return "You need to add some text for me to talk."

    if text[0].islower():
        text = text[0].upper() + text[1:]

    text = spoken_clock_times(text)

    replacements = [
        ("...", ", "),
        ("…",   ", "),
        (":",   ","),
        (" - ", ", "),
        (";",   ", "),
        ("—",   "-"),
        ("–",   "-"),
        (" ,",  ","),
        ("“",   '"'),
        ("”",   '"'),
        ("‘",   "'"),
        ("’",   "'"),
    ]

    for old, new in replacements:
        text = text.replace(old, new)

    text = text.rstrip()

    if not any(text.endswith(mark) for mark in [".", "!", "?", "-", ","]):
        text += "."

    return text


def render_speech(text: str, voice_prompt: str):
    """Render speech audio for one chunk, with Kokoro or PocketTTS depending on the voice."""

    if persona_kokoro.is_kokoro(voice_prompt):
        return persona_kokoro.render(text, voice_prompt)

    state = voice_state_for(voice_prompt)

    return MODEL.generate_audio(state, text)


def sample_rate_for(voice_prompt: str) -> int:
    """The sample rate of the audio a voice renders at."""

    if persona_kokoro.is_kokoro(voice_prompt):
        return persona_kokoro.SAMPLE_RATE

    return MODEL.sample_rate


def start_playing(wav, sample_rate: int, pause: float = 0.0) -> None:
    """Begin playing rendered speech and return at once; play continues on its own. Adds pause seconds of silence at the end."""

    audio = np.asarray(wav, dtype=np.float32).reshape(-1)

    if pause > 0:
        audio = np.concatenate([audio, np.zeros(int(pause * sample_rate), dtype=np.float32)])

    with player_lock:
        sd.play(audio, sample_rate)


def playback_finished() -> bool:
    """True when nothing is playing: no sound started yet, or the last one has
    played to its end or been stopped."""

    with player_lock:
        try:
            stream = sd.get_stream()
        except RuntimeError:
            return True    # sd.play() has never been called

        if stream.closed:
            return True

        return not stream.active


def wait_for_playback() -> None:
    """Return once the sound that is playing has finished (or been stopped).
    Checks every 20 ms instead of using sd.wait() (see player_lock)."""

    while not playback_finished():
        time.sleep(0.02)


@app.post("/stop")
def stop():
    """Stop the audio that is currently playing, and skip any chunks still to come."""

    global stop_requested

    stop_requested = True

    with player_lock:
        sd.stop()

    return {"ok": True}


@app.post("/speak")
def speak(req: SpeakRequest):
    """Render and play one spoken response, chunk by chunk. A reply that
    arrives while another is playing waits for it to finish (see reply_lock)."""

    with reply_lock:
        return speak_one_reply(req)


def speak_one_reply(req: SpeakRequest):
    """Render and play one spoken response, chunk by chunk. Called only with reply_lock held."""

    global stop_requested

    stop_requested = False

    text = normalize_punctuation(req.text)
    chunks = split_into_chunks(text, CHUNK_MIN_WORDS)
    started = time.time()
    first_sound = None

    for number, chunk in enumerate(chunks):
        wav = render_speech(chunk, req.voice_prompt)

        # sd.play replaces whatever is playing, so let the previous chunk finish.
        wait_for_playback()

        if stop_requested:
            break

        if number == 0:
            first_sound = time.time() - started
            try:
                httpx.post(f"{HUB_URL}/playback_start", timeout=1.0)
            except Exception:
                pass  # the hub being briefly unavailable shouldn't hold up playback

        is_last = number == len(chunks) - 1
        start_playing(wav, sample_rate_for(req.voice_prompt), 0.0 if is_last else CHUNK_PAUSE)

    wait_for_playback()

    words = len(text.split())
    print(f"{words} words in {len(chunks)} chunks, first sound after "
          f"{first_sound if first_sound is not None else 0:.2f}s")

    return {"ok": True, "first_sound": first_sound, "words": words, "chunks": len(chunks)}


# ─── Main ────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=PORT)
