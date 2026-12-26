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

"""Timer alert tests: does a card a timer sent belong to that timer, does a
repeating reminder's new card replace its older one, and does cancelling the
timer close its cards so its window stops coming back?

Service-free: imports persona_hub without starting its server. Alerts and
timers are written to a throwaway folder, and the window, notification and
event calls are swapped for stand-ins, so nothing live is touched.

Usage: tests/test_timer_alerts.py      (exit code 0 = every test passed)
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import persona_hub as hub
import persona_popup
import persona_timers


# ─── Helpers ──────────────────────────────────────────────────────────────────

# Every event the hub emitted, and every window closed, during a test.
events         = []
closed_windows = []


def remember_event(event_type, text, **extra):
    """Stand-in for hub.emit(): keep the event instead of sending it."""
    events.append((event_type, text))


def remember_closed_window(persona):
    """Stand-in for persona_popup.close_window(): note which window would close."""
    closed_windows.append(persona)


def do_nothing(*args, **kwargs):
    """Stand-in for the notification, the window and the wake-up timer."""


def fresh_start():
    """Empty alerts and timers in a throwaway folder; swap out every live call."""
    folder = Path(tempfile.mkdtemp())

    persona_popup.ALERTS_FILE = folder / "alerts.json"
    persona_popup.ALERTS_LOG  = folder / "alerts.log"
    persona_popup.alerts.clear()

    persona_timers.TIMERS_FILE = folder / "timers.json"
    persona_timers.TIMERS_LOG  = folder / "timers.log"
    persona_timers.timers.clear()

    persona_popup.notify       = do_nothing
    persona_popup.show_window  = do_nothing
    persona_popup.close_window = remember_closed_window
    hub.emit                   = remember_event
    hub.rearm_wake             = do_nothing

    events.clear()
    closed_windows.clear()
    hub.timer_in_turn.clear()


def popup_during_timer(timer_id, title):
    """Sal's popup tool calling /popup while she answers this timer."""
    hub.timer_in_turn["Sal"] = timer_id
    try:
        return hub.popup(hub.PopupRequest(persona="Sal", message="Time to stretch!", title=title))
    finally:
        hub.timer_in_turn.clear()


def open_ids():
    """The ids of Sal's open alerts, oldest first."""
    found = []
    for alert in persona_popup.open_alerts("Sal"):
        found.append(alert["id"])
    return sorted(found)


# ─── Tests ────────────────────────────────────────────────────────────────────

def test_card_from_timer_turn_carries_timer():
    """A card popped up during a timer's turn is stamped with that timer."""
    fresh_start()

    alert = popup_during_timer(19, "Stretch")

    assert alert["timer"] == 19


def test_card_outside_timer_turn_has_no_timer():
    """A card the owner's own conversation led to belongs to no timer."""
    fresh_start()

    alert = hub.popup(hub.PopupRequest(persona="Sal", message="Lots of what?"))

    assert alert["timer"] == 0


def test_repeat_replaces_older_card():
    """A repeating reminder's new card replaces its older open one."""
    fresh_start()

    first  = popup_during_timer(19, "Stretch")
    second = popup_during_timer(19, "Stretch")

    assert open_ids() == [second["id"]]
    assert first["state"] == "replaced"


def test_other_timers_cards_are_left_alone():
    """Only the same timer's cards are replaced: other cards stay open."""
    fresh_start()

    stretch = popup_during_timer(19, "Stretch")
    pills   = popup_during_timer(18, "Night Pills")
    talk    = hub.popup(hub.PopupRequest(persona="Sal", message="Lots of what?"))

    assert open_ids() == [stretch["id"], pills["id"], talk["id"]]


def test_cancel_closes_cards_and_window():
    """Cancelling a timer closes its open card, and the window once nothing is left."""
    fresh_start()

    timer = persona_timers.add_timer("Sal", "Stretch", "", 15, 15)
    popup_during_timer(timer["id"], "Stretch")

    hub.timer_cancel(timer["id"])

    assert open_ids() == []
    assert closed_windows == ["Sal"]
    assert any("closed: timer" in text for _, text in events)


def test_cancel_leaves_other_cards_and_window():
    """Cancelling one timer leaves other cards open, and the window with them."""
    fresh_start()

    timer = persona_timers.add_timer("Sal", "Stretch", "", 15, 15)
    popup_during_timer(timer["id"], "Stretch")
    talk = hub.popup(hub.PopupRequest(persona="Sal", message="Lots of what?"))

    hub.timer_cancel(timer["id"])

    assert open_ids() == [talk["id"]]
    assert closed_windows == []


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    """Run every test_ function in this file, print PASS or FAIL for each, exit 1 on any failure."""
    tests = []
    for name, value in list(globals().items()):
        if name.startswith("test_") and callable(value):
            tests.append(value)

    failures = 0

    for test in tests:
        try:
            test()
            print(f"PASS  {test.__name__}")
        except Exception as err:
            failures += 1
            print(f"FAIL  {test.__name__}: {type(err).__name__} {err}")

    print(f"{len(tests) - failures} of {len(tests)} passed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
