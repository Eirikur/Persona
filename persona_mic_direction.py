"""Where the ReSpeaker hears each recording from.

Speech input calls start() when a recording opens and stop() when it
closes. In between, a background thread reads the mic's direction of
arrival ten times a second and keeps the angles of readings the mic itself
flags as speech. The angles of the last finished recording go to the hub
with its transcript, and the hub decides whether the owner said it (see
OWNER_DIRECTION in persona_hub.py).

Measured 2026-12-24 with tests/measure_mic_direction.py, mic centered in
front of the owner: owner 170-189 degrees, the owner's partner 110-119, a
steady room noise near 140.

No ReSpeaker (another mic, a machine without one) means no angles: an empty
list, which the hub reads as "can't tell" and accepts. A failed USB read is
skipped -- the LED ring service talks to the same mic and the two now and
then collide.
"""

import contextlib
import io
import threading
import time

import usb.core

from xvf_host import find


# ─── Configuration ────────────────────────────────────────────────────────────

READINGS_PER_SEC = 10


# ─── State ────────────────────────────────────────────────────────────────────

state_lock = threading.Lock()

mic          = None    # the ReSpeaker, once found
recording    = False   # a recording is open: keep reading
angles       = []      # speech angles of the open recording
last_angles  = []      # speech angles of the last finished recording


# ─── Reading the Mic ──────────────────────────────────────────────────────────

def find_mic():
    """The ReSpeaker, or None. Looked up again each time until found, so a
    mic plugged in later is picked up."""
    global mic

    if mic is None:
        try:
            mic = find()
        except usb.core.USBError:
            mic = None

    return mic


def speech_angle():
    """The mic's angle now (0-359) if it hears speech, else None. Also None
    if there's no mic or the read fails."""
    global mic

    device = find_mic()
    if device is None:
        return None

    try:
        # xvf_host prints a line on every read; hide it.
        with contextlib.redirect_stdout(io.StringIO()):
            values = device.read("DOA_VALUE")
    except usb.core.USBError as problem:
        # 19 = no such device: unplugged. Forget it, so it's found again.
        if problem.errno == 19:
            mic = None
        return None

    if values is None:
        return None

    angle, speech = values
    if speech != 1:
        return None

    return angle


def read_while_recording() -> None:
    """Background loop: while a recording is open, keep its speech angles."""
    while True:
        time.sleep(1 / READINGS_PER_SEC)

        with state_lock:
            if not recording:
                continue

        angle = speech_angle()
        if angle is None:
            continue

        with state_lock:
            if recording:
                angles.append(angle)


# ─── Recording Hooks ──────────────────────────────────────────────────────────

def start() -> None:
    """A recording opened: begin collecting its angles."""
    global recording, angles

    with state_lock:
        angles    = []
        recording = True


def stop() -> None:
    """The recording closed: its angles become the last recording's."""
    global recording, last_angles

    with state_lock:
        recording   = False
        last_angles = angles


def take_last_angles() -> list:
    """The last finished recording's speech angles, handed over once (an
    empty list after that, or if the mic heard no speech or isn't there)."""
    global last_angles

    with state_lock:
        taken       = last_angles
        last_angles = []

    return taken


def begin() -> None:
    """Start the background reader. Called once, when speech input starts."""
    threading.Thread(target=read_while_recording, daemon=True).start()
