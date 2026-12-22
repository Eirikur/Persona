"""Persona timers — a persona asks to be woken at a time, with a note to itself.

A persona sets a timer for a moment ("2026-12-22 15:00", local time) or
for some minutes from now, with a note saying what to do then. When the
moment comes, the hub hands the timer back to that persona (see
start_checker()). A timer may repeat every so many minutes.

A timer is "waiting" until it fires, then "fired"; or "cancelled". A
repeating timer stays "waiting" and only moves its due time on.

Due times are kept as local wall-clock time, and one checker thread
compares them with the clock every CHECK_SECONDS. There is no
threading.Timer per timer: that counts on a clock that stops while the
machine sleeps, so timers would fire late after a suspend. The same check
fires, on the first pass, anything that came due while the hub was down.

Waiting timers, and fired or cancelled ones from the last week, are saved
in timers.json (TIMERS_FILE in persona_schemas.py), so they survive a hub
restart. Every event is also written as one line to logs/timers.log,
which is never trimmed.

See notes/2026-12-19-timers-design.md.
"""

import json
import threading
import time
from datetime import datetime, timedelta

from persona_schemas import TIMERS_FILE, TIMERS_LOG


# ─── Configuration ────────────────────────────────────────────────────────────

CHECK_SECONDS = 20   # how often the checker looks for due timers

# The checker's first look waits this long after the hub starts, so that a
# timer that came due while Persona was down isn't handed to its persona
# before the LLM and speech services are up (as after a reboot).
FIRST_CHECK_DELAY_SECONDS = 30

# A timer firing more than this after its due time is "late" (the hub was
# down, or the machine asleep), and the persona is told by how much.
LATE_AFTER_SECONDS = 60

ENDED_DAYS_KEPT = 7   # fired or cancelled timers older than this leave timers.json

# The one format for a due time, in timers.json and in what a persona sends:
# local wall-clock time, e.g. "2026-12-22 15:00".
AT_FORMAT  = "%Y-%m-%d %H:%M"
DUE_FORMAT = "%Y-%m-%d %H:%M:%S"


# ─── The Timers ───────────────────────────────────────────────────────────────

# Every kept timer, oldest first. Each is a dict:
#   id, persona, note, due ("2026-12-22 15:00:00", local time),
#   repeat_minutes (0 = once), state ("waiting", "fired" or "cancelled"),
#   set (seconds since 1970), ended (seconds, or 0),
#   fired_count (how many times it has fired)
timers = []

# The highest id ever given, saved with the timers, so an id is never
# given twice, even after old timers have left timers.json.
last_id = 0

timers_lock = threading.Lock()


def when_text(moment: datetime) -> str:
    """A moment as the owner would say it, e.g. "Tuesday, December 22, 3:00 PM"."""
    hour = moment.hour % 12
    if hour == 0:
        hour = 12

    return moment.strftime("%A, %B ") + str(moment.day) + f", {hour}:{moment.minute:02d} " + moment.strftime("%p")


def spoken_when(moment: datetime) -> str:
    """
    A coming moment the way a person says it, for reading back to the
    owner: "today at 12:17 PM", "tomorrow at 2:00 PM", "Wednesday at
    11:30 AM" within the week, and with the date further out:
    "Saturday, January 9, at 3:00 PM".
    """
    hour = moment.hour % 12
    if hour == 0:
        hour = 12

    clock     = f"{hour}:{moment.minute:02d} " + moment.strftime("%p")
    days_away = (moment.date() - datetime.now().date()).days

    if days_away == 0:
        return "today at " + clock

    if days_away == 1:
        return "tomorrow at " + clock

    if 1 < days_away < 7:
        return moment.strftime("%A") + " at " + clock

    return moment.strftime("%A, %B ") + str(moment.day) + ", at " + clock


def due_moment(timer: dict) -> datetime:
    """A timer's due time, as a datetime."""
    return datetime.strptime(timer["due"], DUE_FORMAT)


def next_id() -> int:
    """A new timer id, never given before. Call with timers_lock held."""
    global last_id

    last_id = last_id + 1
    return last_id


def find_timer(timer_id: int) -> dict | None:
    """The kept timer with this id, or None."""
    for timer in timers:
        if timer["id"] == timer_id:
            return timer

    return None


def waiting_timers(persona: str) -> list[dict]:
    """This persona's waiting timers, soonest first."""
    with timers_lock:
        found = [timer for timer in timers if timer["persona"] == persona and timer["state"] == "waiting"]

    found.sort(key=lambda timer: timer["due"])
    return found


def every_waiting_timer() -> list[dict]:
    """Copies of every persona's waiting timers, for the wake-up (see persona_wake.py)."""
    with timers_lock:
        return [dict(timer) for timer in timers if timer["state"] == "waiting"]


# ─── Saving and Logging ───────────────────────────────────────────────────────

def load() -> None:
    """Read the kept timers and the last id from timers.json, if there is one. Called once at hub startup."""
    global last_id

    if not TIMERS_FILE.exists():
        return

    saved = json.loads(TIMERS_FILE.read_text())

    with timers_lock:
        timers.clear()
        timers.extend(saved["timers"])
        last_id = saved["last_id"]


def save() -> None:
    """
    Write the timers to timers.json: every waiting one, and the fired or
    cancelled ones from the last ENDED_DAYS_KEPT days. Older ones are
    dropped here; they stay in timers.log. Call with timers_lock held.
    """
    cutoff = time.time() - ENDED_DAYS_KEPT * 24 * 60 * 60

    kept = []
    for timer in timers:
        if timer["state"] == "waiting" or timer["ended"] >= cutoff:
            kept.append(timer)

    timers[:] = kept

    TIMERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    saved = {"last_id": last_id, "timers": timers}
    TIMERS_FILE.write_text(json.dumps(saved, indent=2))


def log_event(event: str, timer: dict) -> None:
    """Add one line to logs/timers.log: when, what happened, and the whole timer as JSON."""
    now  = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = now + "  " + event + "  " + json.dumps(timer) + "\n"

    TIMERS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(TIMERS_LOG, "a") as log_file:
        log_file.write(line)


# ─── Setting and Cancelling ───────────────────────────────────────────────────

def add_timer(persona: str, note: str, at: str = "", in_minutes: float = 0, repeat_minutes: float = 0) -> dict:
    """
    Keep a new waiting timer for this persona, save it, log it, and return
    it. Give exactly one of `at` ("2026-12-22 15:00", local time) or
    `in_minutes`. Raises ValueError, with a message the persona can read,
    if the time is missing, unreadable or already past.
    """
    now = datetime.now()

    if at and in_minutes:
        raise ValueError("Give either a time (at) or a number of minutes (in_minutes), not both.")

    if at:
        try:
            due = datetime.strptime(at.strip(), AT_FORMAT)
        except ValueError:
            raise ValueError("Can't read the time " + repr(at) + ": write it like 2026-12-22 15:00 (local, 24-hour).")
    elif in_minutes > 0:
        due = now + timedelta(minutes=in_minutes)
    else:
        raise ValueError("No time given: give a time (at) or a number of minutes from now (in_minutes).")

    if due <= now:
        raise ValueError(when_text(due) + " has already passed; it is now " + when_text(now) + ".")

    if repeat_minutes < 0:
        raise ValueError("repeat_minutes can't be negative.")

    with timers_lock:
        timer = {
            "id":             next_id(),
            "persona":        persona,
            "note":           note,
            "due":            due.strftime(DUE_FORMAT),
            "repeat_minutes": repeat_minutes,
            "state":          "waiting",
            "set":            time.time(),
            "ended":          0,
            "fired_count":    0,
        }
        timers.append(timer)
        save()

    log_event("set", timer)
    return timer


def cancel_timer(timer_id: int) -> dict | None:
    """Cancel a waiting timer, save and log it, and return it. None if there is no such waiting timer."""
    with timers_lock:
        timer = find_timer(timer_id)
        if timer is None or timer["state"] != "waiting":
            return None

        timer["state"] = "cancelled"
        timer["ended"] = time.time()
        save()

    log_event("cancelled", timer)
    return timer


# ─── Firing ───────────────────────────────────────────────────────────────────

def take_due_timers() -> list[dict]:
    """
    Every waiting timer whose time has come, marked as fired, saved and
    logged. Each returned dict is a copy with two keys added: "was_due",
    the due time it fired for (a repeating timer's "due" has already moved
    on), and "late_seconds" (0 when it fired on time).

    A repeating timer stays waiting, its due time moved on by its repeat
    until it is in the future again: after a long outage it fires once,
    not once for every repeat it missed. The step is done in local
    wall-clock time, so a daily 2 PM timer stays at 2 PM across a
    daylight-saving change.
    """
    now   = datetime.now()
    taken = []

    with timers_lock:
        for timer in timers:
            if timer["state"] != "waiting":
                continue

            due = due_moment(timer)
            if due > now:
                continue

            due_text = timer["due"]

            late = (now - due).total_seconds()
            if late < LATE_AFTER_SECONDS:
                late = 0

            timer["fired_count"] = timer["fired_count"] + 1

            if timer["repeat_minutes"] > 0:
                step = timedelta(minutes=timer["repeat_minutes"])
                while due <= now:
                    due = due + step
                timer["due"] = due.strftime(DUE_FORMAT)
            else:
                timer["state"] = "fired"
                timer["ended"] = time.time()

            fired = dict(timer)
            fired["was_due"]      = due_text
            fired["late_seconds"] = late
            taken.append(fired)

        if taken:
            save()

    for fired in taken:
        log_event("fired", fired)

    return taken


def duration_text(seconds: float) -> str:
    """A length of time in words, to the minute, e.g. "2 hours 10 minutes" or "1 minute"."""
    minutes = max(1, round(seconds / 60))
    days    = minutes // (24 * 60)
    hours   = (minutes // 60) % 24
    minutes = minutes % 60

    parts = []
    for count, unit in [(days, "day"), (hours, "hour"), (minutes, "minute")]:
        if count == 1:
            parts.append("1 " + unit)
        elif count > 1:
            parts.append(str(count) + " " + unit + "s")

    return " ".join(parts)


def fired_message(timer: dict) -> str:
    """
    What the persona hears when its timer fires (a fired copy from
    take_due_timers): when it set the timer and for when, whether it is
    late, its own note, and what to do now, including the [quiet] answer.
    """
    set_at = datetime.fromtimestamp(timer["set"])
    due_at = datetime.strptime(timer["was_due"], DUE_FORMAT)

    text = ("[Timer " + str(timer["id"]) + " — you set this on " + when_text(set_at)
            + ", for " + when_text(due_at) + ".")

    if timer["late_seconds"]:
        text = (text + " It is " + duration_text(timer["late_seconds"])
                + " late: Persona was not running at that time.")
    else:
        text = text + " It fired on time."

    if timer["repeat_minutes"]:
        text = (text + " It repeats every " + duration_text(timer["repeat_minutes"] * 60)
                + "; this is time " + str(timer["fired_count"]) + ".")

    text = text + "]\n"
    text = text + "Your note: " + timer["note"] + "\n"
    text = (text + "First decide whether this still needs doing. Then speak, send a popup,"
            + " or both. If nothing needs saying, reply only: [quiet]")

    return text


def start_checker(on_fire) -> None:
    """
    Start the checker thread: every CHECK_SECONDS, each due timer is passed
    to on_fire(timer). The first check comes FIRST_CHECK_DELAY_SECONDS
    after startup, and fires the timers that came due while the hub was
    down. An error in on_fire is printed and the checker carries on.
    """

    def check_forever():
        """The checker thread's loop."""
        time.sleep(FIRST_CHECK_DELAY_SECONDS)

        while True:
            for timer in take_due_timers():
                try:
                    on_fire(timer)
                except Exception as err:
                    print("timer " + str(timer["id"]) + ": on_fire failed: " + str(err))

            time.sleep(CHECK_SECONDS)

    threading.Thread(target=check_forever, daemon=True).start()
