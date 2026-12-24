#!/usr/bin/env -S uv run --no-project --script
"""Measure where the ReSpeaker hears voices from, phase by phase.

Decides whether mic direction can tell the owner from someone else in the
room. For each phase (silence, owner in the usual seat, the other person in
their usual spot, ...) it reads the mic's direction about ten times a
second and prints a summary. Every reading is saved to
logs/mic_direction_measure.json for a closer look.

Two direction values are read each time:
  DOA_VALUE                   -- angle 0-359, and the mic's own speech flag
  AUDIO_MGR_SELECTED_AZIMUTHS -- the firmware's speech-weighted direction
                                 (radians; not a number when nobody speaks)

Run from the repo folder, with Persona muted so nothing gets answered:
    tests/measure_mic_direction.py
The LED ring service can keep running; it uses the same mic.
"""
# /// script
# requires-python = ">=3.9"
# dependencies = [
#    "pyusb",
#    "libusb_package",
# ]
# ///

import contextlib
import io
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import usb.core

from xvf_host import find


# ─── Configuration ────────────────────────────────────────────────────────────

SECONDS_PER_PHASE = 10
READINGS_PER_SEC  = 10
RESULTS_FILE      = Path(__file__).resolve().parent.parent / "logs" / "mic_direction_measure.json"

# What to do in each phase, said to whoever is at the keyboard.
PHASES = (
    ("silence",         "Nobody talks."),
    ("owner seated",    "The owner talks normally from the usual seat."),
    ("owner turned",    "The owner talks while leaning back or turned away."),
    ("other person",    "The other person talks from where they usually are."),
    ("other moving",    "The other person talks while walking around the room."),
    ("both",            "Both talk at once."),
    ("persona voice",   "Play something through the speakers (a persona reply, or music)."),
)


# ─── Reading the Mic ──────────────────────────────────────────────────────────

def quiet_read(mic, name: str):
    """One value from the mic. xvf_host prints a line on every read; hide it."""
    with contextlib.redirect_stdout(io.StringIO()):
        return mic.read(name)


def one_reading(mic) -> dict:
    """The angle, the speech flag and the speech-weighted direction, now."""
    angle, speech = quiet_read(mic, "DOA_VALUE")
    azimuths      = quiet_read(mic, "AUDIO_MGR_SELECTED_AZIMUTHS")

    weighted = None
    if not math.isnan(azimuths[0]):
        weighted = round(math.degrees(azimuths[0]) % 360)

    return {
        "time":     round(time.time(), 2),
        "angle":    angle,
        "speech":   speech,
        "weighted": weighted,
    }


# ─── Summaries ────────────────────────────────────────────────────────────────

def angle_spread(angles: list) -> str:
    """
    The middle of a set of angles and how far most of them stray from it,
    e.g. "131° ±12°". The middle is the circular mean, so 355° and 5°
    average to 0°, not 180°.
    """
    if not angles:
        return "none"

    x = sum(math.cos(math.radians(a)) for a in angles)
    y = sum(math.sin(math.radians(a)) for a in angles)
    middle = math.degrees(math.atan2(y, x)) % 360

    # How far each one is from the middle, the short way round.
    distances = []
    for a in angles:
        apart = abs(a - middle) % 360
        if apart > 180:
            apart = 360 - apart
        distances.append(apart)

    # Most of them: the distance 80% of readings fall within.
    distances.sort()
    most = distances[int(len(distances) * 0.8) - 1] if len(distances) >= 5 else distances[-1]

    return str(round(middle) % 360) + "° ±" + str(round(most)) + "°"


def summary(readings: list) -> str:
    """One line about a phase: speech share, then both directions."""
    speaking = [r for r in readings if r["speech"] == 1]
    weighted = [r["weighted"] for r in readings if r["weighted"] is not None]

    share = round(100 * len(speaking) / len(readings)) if readings else 0

    return ("speech in " + str(share) + "% of readings;  angle while speech: "
            + angle_spread([r["angle"] for r in speaking])
            + ";  weighted: " + angle_spread(weighted)
            + " (" + str(len(weighted)) + " readings)")


# ─── Running the Phases ───────────────────────────────────────────────────────

def run_phase(mic, name: str, what: str) -> list:
    """Wait for Enter, then read for SECONDS_PER_PHASE and summarize."""
    print()
    print("── " + name + " ──  " + what)
    input("Press Enter to start (" + str(SECONDS_PER_PHASE) + " s), then begin. ")

    readings = []
    failed   = 0
    end = time.time() + SECONDS_PER_PHASE

    # Now and then a read fails, most likely because the LED ring service
    # spoke to the mic at the same moment. Skip it and count it.
    while time.time() < end:
        try:
            readings.append(one_reading(mic))
        except usb.core.USBError:
            failed += 1
        time.sleep(1 / READINGS_PER_SEC)

    print("   " + summary(readings))
    if failed:
        print("   (" + str(failed) + " readings failed and were skipped)")
    return readings


def main() -> None:
    """Every phase in turn, then save all readings."""
    mic = find()
    if mic is None:
        print("ReSpeaker not found.")
        return

    # Saved after every phase, so stopping early keeps what was measured.
    results = {}
    for name, what in PHASES:
        results[name] = run_phase(mic, name, what)
        RESULTS_FILE.write_text(json.dumps(results, indent=1))

    print()
    print("Saved every reading to " + str(RESULTS_FILE))


if __name__ == "__main__":
    main()
