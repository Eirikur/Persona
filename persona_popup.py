"""Persona pop-up alerts — a window a persona can put in front of the owner.

A persona sends an alert: a message, an optional title, and the buttons
it wants under it (just "Okay" when it gives none). Each persona has one
alert window, titled "Alert from Sal", where its alerts are cards, newest
first. A second alert brings the open window forward instead of opening
another, so a persona sending many alerts can't pile up windows.

An alert is "open" until the owner presses one of its buttons; then it
is "answered", and the button pressed is kept with it. An alert still open
when the hub starts is marked "missed" and shown again, and any open alert
is announced again every REANNOUNCE_SECONDS until it is answered (see
start_announcer()).

Open alerts, and answered ones from the last week, are saved in
alerts.json (ALERTS_FILE in persona_schemas.py), so they survive a hub
restart. Every event is also written as one line to logs/alerts.log,
which is never trimmed.

See notes/2026-12-06-popup-alerts-design.md.
"""

import json
import subprocess
import threading
import time
from datetime import datetime
from urllib.parse import quote

from persona_schemas import ALERTS_FILE, ALERTS_LOG
from persona_side_window import show_window as show_side_window


# ─── Configuration ────────────────────────────────────────────────────────────

DEFAULT_BUTTONS = ["Okay"]

ANSWERED_DAYS_KEPT = 7   # answered alerts older than this leave alerts.json

# An open alert nobody has answered is announced again (notification, and
# its window brought forward) every REANNOUNCE_SECONDS: a "leave now for
# the appointment" alert must not sit unseen behind other windows.
REANNOUNCE_SECONDS     = 5 * 60
ANNOUNCER_LOOK_SECONDS = 30      # how often the announcer looks

# At hub startup, alerts left open are shown again this long after the hub
# starts: the chat window starts last, and the alert window is placed beside it.
STARTUP_SHOW_DELAY_SECONDS = 20

ALERT_WINDOW_WIDTH = 1200

# 127.0.0.1, not localhost: Chromium keeps a zoom level per host name, and
# the chat window's localhost is zoomed to 300%. Under its own host name the
# alert page shows at 100%, so the font sizes in persona_popup.html are
# what the owner sees, whatever the chat window's zoom.
ALERT_WINDOW_URL   = "http://127.0.0.1:8400/ui/persona_popup.html?persona="

# The window title is "Alert from " plus the persona's short name. The
# page sets the same title for itself (see persona_popup.html), and the
# hub finds the window again by it, so the persona can't change it.
ALERT_WINDOW_PREFIX = "Alert from "


# ─── The Alerts ───────────────────────────────────────────────────────────────

# Every kept alert, oldest first. Each is a dict:
#   id, persona, title, message, buttons, state ("open" or "answered"),
#   sent (seconds since 1970), sent_text ("Sunday 4:12 PM"),
#   answer (the button pressed, or ""), answered (seconds, or 0),
#   missed (True if it was still open at a hub start),
#   announced (seconds: when it was last shown or announced)
alerts = []

# The highest id ever given, saved with the alerts, so an id is never
# given twice, even after old alerts have left alerts.json.
last_id = 0

alerts_lock = threading.Lock()


def time_text(seconds: float) -> str:
    """A moment as the owner would say it, e.g. "Sunday 4:12 PM"."""
    moment = datetime.fromtimestamp(seconds)

    hour = moment.hour % 12
    if hour == 0:
        hour = 12

    return moment.strftime("%A") + f" {hour}:{moment.minute:02d} " + moment.strftime("%p")


def next_id() -> int:
    """A new alert id, never given before. Call with alerts_lock held."""
    global last_id

    last_id = last_id + 1
    return last_id


def find_alert(alert_id: int) -> dict | None:
    """The kept alert with this id, or None."""
    for alert in alerts:
        if alert["id"] == alert_id:
            return alert

    return None


def open_alerts(persona: str) -> list[dict]:
    """This persona's open alerts, newest first, for its window."""
    with alerts_lock:
        found = [alert for alert in alerts if alert["persona"] == persona and alert["state"] == "open"]

    found.reverse()
    return found


# ─── Saving and Logging ───────────────────────────────────────────────────────

def load() -> None:
    """Read the kept alerts and the last id from alerts.json, if there is one. Called once at hub startup."""
    global last_id

    if not ALERTS_FILE.exists():
        return

    saved = json.loads(ALERTS_FILE.read_text())

    with alerts_lock:
        alerts.clear()
        alerts.extend(saved["alerts"])
        last_id = saved["last_id"]


def save() -> None:
    """
    Write the alerts to alerts.json: every open one, and the answered ones
    from the last ANSWERED_DAYS_KEPT days. Older answered ones are dropped
    here; they stay in alerts.log. Call with alerts_lock held.
    """
    cutoff = time.time() - ANSWERED_DAYS_KEPT * 24 * 60 * 60

    kept = []
    for alert in alerts:
        if alert["state"] == "open" or alert["answered"] >= cutoff:
            kept.append(alert)

    alerts[:] = kept

    ALERTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    saved = {"last_id": last_id, "alerts": alerts}
    ALERTS_FILE.write_text(json.dumps(saved, indent=2))


def log_event(event: str, alert: dict) -> None:
    """Add one line to logs/alerts.log: when, what happened, and the whole alert as JSON."""
    now  = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = now + "  " + event + "  " + json.dumps(alert) + "\n"

    ALERTS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(ALERTS_LOG, "a") as log_file:
        log_file.write(line)


# ─── Sending and Answering ────────────────────────────────────────────────────

def add_alert(persona: str, title: str, message: str, buttons: list[str],
              actions: dict | None = None, timer_id: int = 0) -> dict:
    """
    Keep a new open alert from this persona, save it, log it, and return it.

    timer_id is the timer whose turn sent it, 0 if none. A repeating
    reminder's new card replaces its older open one, so its cards never
    pile up, and cancelling the timer closes its card (see
    close_timer_alerts()).

    actions is for alerts the hub itself sends (System's): for each button
    label, what the hub should do when it is pressed, e.g. {"kind":
    "set_model", ...}. An alert with actions is not answered by a persona;
    see do_alert_action() in persona_hub.py. A button with no action (Okay)
    just closes the alert.
    """
    if not buttons:
        buttons = DEFAULT_BUTTONS

    if actions is None:
        actions = {}

    now      = time.time()
    replaced = []

    with alerts_lock:
        if timer_id:
            for older in alerts:
                if older["state"] == "open" and older.get("timer") == timer_id:
                    older["state"]    = "replaced"
                    older["answered"] = now
                    replaced.append(older)

        alert = {
            "id":        next_id(),
            "persona":   persona,
            "title":     title,
            "message":   message,
            "buttons":   list(buttons),
            "state":     "open",
            "sent":      now,
            "sent_text": time_text(now),
            "answer":    "",
            "answered":  0,
            "missed":    False,
            "announced": now,
            "actions":   actions,
            "timer":     timer_id,
        }
        alerts.append(alert)
        save()

    for older in replaced:
        log_event("replaced by alert " + str(alert["id"]), older)

    log_event("sent", alert)
    return alert


def close_timer_alerts(timer_id: int) -> list[dict]:
    """
    Close every open card this timer sent, because the timer was cancelled:
    a cancelled reminder shouldn't keep bringing its window back. Saved,
    logged, and returned.
    """
    now    = time.time()
    closed = []

    with alerts_lock:
        for alert in alerts:
            if alert["state"] == "open" and alert.get("timer") == timer_id:
                alert["state"]    = "closed"
                alert["answered"] = now
                closed.append(alert)

        if closed:
            save()

    for alert in closed:
        log_event("closed, timer " + str(timer_id) + " cancelled", alert)

    return closed


def answer_alert(alert_id: int, button: str) -> dict | None:
    """
    Mark an open alert answered with the button the owner pressed, save
    and log it, and return it. None if there is no such open alert, or the
    button isn't one of its own.
    """
    with alerts_lock:
        alert = find_alert(alert_id)

        if alert is None or alert["state"] != "open":
            return None
        if button not in alert["buttons"]:
            return None

        alert["state"]    = "answered"
        alert["answer"]   = button
        alert["answered"] = time.time()
        save()

    log_event("answered", alert)
    return alert


# ─── The Window and the Notification ──────────────────────────────────────────

def window_title(persona: str) -> str:
    """The alert window's title for this persona, e.g. "Alert from Sal"."""
    return ALERT_WINDOW_PREFIX + persona


def show_window(persona: str, chat_title: str) -> None:
    """Bring this persona's alert window to the front, opening it beside the chat window first if it isn't open."""
    url = ALERT_WINDOW_URL + quote(persona)
    show_side_window(window_title(persona), url, ALERT_WINDOW_WIDTH, chat_title)


def close_window(persona: str) -> None:
    """Close this persona's alert window, via wmctrl (X11 only). Nothing happens if it isn't open."""
    try:
        subprocess.Popen(["wmctrl", "-c", window_title(persona)])
    except FileNotFoundError:
        print("close_window: wmctrl not found -- skipping")


def notify(alert: dict) -> None:
    """
    A desktop notification for the alert: the window title and the
    persona's own title as the heading, the message below. notify-send
    works on Wayland too, where the window can't be brought forward.
    """
    summary = window_title(alert["persona"])
    if alert["title"]:
        summary = summary + ": " + alert["title"]

    if alert.get("missed"):
        summary = "Missed — " + summary

    try:
        subprocess.Popen(["notify-send", summary, alert["message"]])
    except FileNotFoundError:
        print("notify: notify-send not found -- skipping")


# ─── Missed Alerts and Announcing Again ───────────────────────────────────────

def mark_missed() -> None:
    """
    Mark every open alert as missed: it was still open when the hub
    stopped, so the owner may never have seen it. Called once at hub
    startup, after load(). The announcer then shows them again.
    """
    with alerts_lock:
        found = [alert for alert in alerts if alert["state"] == "open"]

        for alert in found:
            alert["missed"]    = True
            alert["announced"] = 0

        if found:
            save()

    for alert in found:
        log_event("missed", alert)


def take_alerts_to_announce() -> list[dict]:
    """
    Every open alert not shown or announced for REANNOUNCE_SECONDS, marked
    as announced now, saved and logged. A missed alert from startup comes
    first time round, since its "announced" is 0.
    """
    now   = time.time()
    taken = []

    with alerts_lock:
        for alert in alerts:
            if alert["state"] != "open":
                continue

            if now - alert.get("announced", 0) < REANNOUNCE_SECONDS:
                continue

            alert["announced"] = now
            taken.append(alert)

        if taken:
            save()

    for alert in taken:
        log_event("announced again", alert)

    return taken


def start_announcer(chat_title: str) -> None:
    """
    Start the announcer thread. STARTUP_SHOW_DELAY_SECONDS after the hub
    starts it shows the missed alerts again; from then on, every
    ANNOUNCER_LOOK_SECONDS, any open alert unanswered for REANNOUNCE_SECONDS
    gets its notification again and its window brought forward.
    """

    def announce_forever():
        """The announcer thread's loop."""
        time.sleep(STARTUP_SHOW_DELAY_SECONDS)

        while True:
            taken    = take_alerts_to_announce()
            personas = []

            for alert in taken:
                notify(alert)
                if alert["persona"] not in personas:
                    personas.append(alert["persona"])

            for persona in personas:
                show_window(persona, chat_title)

            time.sleep(ANNOUNCER_LOOK_SECONDS)

    threading.Thread(target=announce_forever, daemon=True).start()

