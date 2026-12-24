"""Did the owner say it? A verdict from where the mic heard a recording.

Speech input sends the mic's speech angles for each recording (see
persona_mic_direction.py). A recording counts as the owner's when enough of
its angles fall in the owner's sector. For now the verdict is only shown on
the bubble ("you · 182°", "other? · 112°") and in the hub log: nothing is
blocked until a day of real use shows where everyone else in the room shows
up (2026-12-24).

Measured 2026-12-24, mic centered in front of the owner: owner 170-189
degrees, swinging wider because the owner sits close to the mic; the
owner's partner at the desk side 110-119; a steady room noise near 140.
Moving the mic means measuring again (tests/measure_mic_direction.py).
"""

import math


# ─── Configuration ────────────────────────────────────────────────────────────

OWNER_DIRECTION = 180    # degrees: where the owner sits, seen from the mic
OWNER_SECTOR    = 35     # degrees either side of OWNER_DIRECTION that still count
OWNER_SHARE     = 0.3    # share of a recording's angles that must be in the sector
FEWEST_READINGS = 5      # fewer angles than this: can't tell, no verdict


# ─── Angles ───────────────────────────────────────────────────────────────────

def degrees_apart(a: float, b: float) -> float:
    """How far apart two angles are, the short way round (0-180)."""
    apart = abs(a - b) % 360
    if apart > 180:
        apart = 360 - apart
    return apart


def middle_angle(angles: list) -> int:
    """
    The middle of a set of angles: the circular mean, so 355° and 5°
    average to 0°, not 180°.
    """
    x = sum(math.cos(math.radians(a)) for a in angles)
    y = sum(math.sin(math.radians(a)) for a in angles)
    return round(math.degrees(math.atan2(y, x))) % 360


# ─── The Verdict ──────────────────────────────────────────────────────────────

def owner_share(angles: list) -> float:
    """The share of these angles that fall in the owner's sector (0 to 1)."""
    inside = 0
    for angle in angles:
        if degrees_apart(angle, OWNER_DIRECTION) <= OWNER_SECTOR:
            inside += 1

    return inside / len(angles)


def heard_from(angles: list) -> str:
    """
    The bubble's label for a recording: "you · 182°" if enough of its angles
    are in the owner's sector, "other? · 112°" if not, "" if there are too
    few angles to tell (no ReSpeaker, or a very short recording).
    """
    if len(angles) < FEWEST_READINGS:
        return ""

    if owner_share(angles) < OWNER_SHARE:
        return "other? · " + str(middle_angle(angles)) + "°"

    # The owner's own angle: the middle of the readings in the sector, so
    # someone else talking in the same recording doesn't pull it off.
    inside = []
    for angle in angles:
        if degrees_apart(angle, OWNER_DIRECTION) <= OWNER_SECTOR:
            inside.append(angle)

    return "you · " + str(middle_angle(inside)) + "°"
