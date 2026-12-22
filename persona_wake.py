"""Persona wake — start Persona in time for a timer, if it isn't running.

Timers live in the hub (persona_timers.py), so they can only fire while the
hub runs. To cover the times Persona is stopped, the hub keeps ONE systemd
user timer, persona-wake.timer, set WAKE_LEAD_SECONDS before its soonest
timer. When it goes off it runs persona_wake.sh, which starts Persona if
the hub isn't up and does nothing if it is.

There is only ever one wake-up, rewritten by arm() whenever the timers
change (set, cancelled, fired, or a repeat moved on). It carries no timer
data, only a time, so a wake-up left over from a cancelled timer is
harmless: Persona starts, finds nothing due, and arm() points the wake-up
at the next timer.

Not every timer wakes Persona. One that repeats more often than daily
(stretch every 5 minutes, hourly checks) would start Persona again every
time the owner stopped it, so only one-time timers and those repeating
every day or longer do.

The wake-up is Persistent, so a wake time missed while the machine was off
runs at the next login. A suspended machine is not woken (that would need
WakeSystem=, which user timers may not be allowed). Linux and systemd only.

See notes/2026-12-19-timers-design.md.
"""

import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from persona_timers import due_moment


# ─── Configuration ────────────────────────────────────────────────────────────

WAKE_LEAD_SECONDS = 120   # start Persona this long before the timer is due

# Repeating timers wake Persona only if they repeat this seldom or less often:
# a day. Morning pills and evening pills are two daily timers, and both wake.
WAKE_MIN_REPEAT_MINUTES = 24 * 60

UNIT_DIR     = Path.home() / ".config" / "systemd" / "user"
TIMER_UNIT   = "persona-wake.timer"
SERVICE_UNIT = "persona-wake.service"
WAKE_SCRIPT  = Path(__file__).parent / "persona_wake.sh"


# ─── Which Timer, and When ────────────────────────────────────────────────────

def wakes_persona(timer: dict) -> bool:
    """True if this timer should start Persona when it's stopped: once-only, or repeating daily or less often."""
    repeat = timer["repeat_minutes"]
    return repeat == 0 or repeat >= WAKE_MIN_REPEAT_MINUTES


def wake_time(timers: list[dict]) -> datetime | None:
    """
    When Persona should next be started: WAKE_LEAD_SECONDS before the
    soonest waiting timer that wakes Persona, or None if there is none.
    A timer due sooner than the lead time is woken for at its due time.
    """
    now  = datetime.now()
    dues = []

    for timer in timers:
        if timer["state"] == "waiting" and wakes_persona(timer):
            dues.append(due_moment(timer))

    if not dues:
        return None

    due  = min(dues)
    wake = due - timedelta(seconds=WAKE_LEAD_SECONDS)

    if wake <= now:
        wake = due

    return wake


# ─── The systemd Units ────────────────────────────────────────────────────────

def service_text() -> str:
    """The persona-wake.service unit: run persona_wake.sh once."""
    return ("[Unit]\n"
            "Description=Start Persona for a timer, if it isn't running\n"
            "\n"
            "[Service]\n"
            "Type=oneshot\n"
            "ExecStart=" + str(WAKE_SCRIPT) + "\n")


def timer_text(wake: datetime) -> str:
    """The persona-wake.timer unit: go off once at this moment, or at the next login if it was missed."""
    return ("[Unit]\n"
            "Description=Start Persona for its next timer (written by the hub, see persona_wake.py)\n"
            "\n"
            "[Timer]\n"
            "OnCalendar=" + wake.strftime("%Y-%m-%d %H:%M:%S") + "\n"
            "Persistent=true\n"
            "AccuracySec=1s\n"
            "\n"
            "[Install]\n"
            "WantedBy=timers.target\n")


def systemctl(*words: str) -> None:
    """Run one `systemctl --user` command; a failure is printed, not raised."""
    command = ["systemctl", "--user"] + list(words)
    done    = subprocess.run(command, capture_output=True, text=True, timeout=10)

    if done.returncode != 0:
        print("persona_wake: " + " ".join(command) + " failed: " + done.stderr.strip())


def arm(timers: list[dict]) -> str:
    """
    Point the one wake-up at the soonest timer that wakes Persona, or take
    it away if there is none. Called by the hub whenever the timers change.
    Returns a line for hub.log.
    """
    wake        = wake_time(timers)
    timer_path  = UNIT_DIR / TIMER_UNIT

    if wake is None:
        if timer_path.exists():
            systemctl("disable", "--now", TIMER_UNIT)
            timer_path.unlink()
            systemctl("daemon-reload")
        return "wake-up: none (no timer needs Persona started)"

    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    (UNIT_DIR / SERVICE_UNIT).write_text(service_text())
    timer_path.write_text(timer_text(wake))

    systemctl("daemon-reload")
    systemctl("enable", TIMER_UNIT)
    systemctl("restart", TIMER_UNIT)

    return "wake-up: Persona will be started if needed at " + wake.strftime("%Y-%m-%d %H:%M:%S")
