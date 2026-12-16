# 2026-12-06 — Pop-up alerts: design

Branch `time-awareness`. Step 2 of the order in
notes/2026-12-05-time-awareness-design.md: a general-purpose pop-up the
persona controls, built before timers because timers will use it.
Decided with the owner on 2026-12-06; build approved.


## Accepted decisions

**The tool.** `popup(message, title, buttons)`. title and buttons are
optional. Given to Sal, Hal, System and Major for now (their `tools` lists
in state.json; edit only while the hub is stopped, since the hub's save()
overwrites the file). A persona-editing UI may come later.

**The window.** One window per persona, titled "Alert from Sal" (the
short persona name). The title is fixed: the hub finds the window again
by its exact title, and the owner agrees a window with one purpose should
have a fixed title. Each alert is a card inside the window, newest at the
top: the persona's own title as the card's heading, the message, the time
it was sent, and a row of buttons along the bottom. A second alert brings
the existing window forward rather than opening another (chosen so a
spamming persona, e.g. System on a machine out of resources, can't pile
up windows).

**Also a desktop notification** (notify-send) with the persona's title,
since wmctrl/xdotool are X11 only and merlot has no speech.

**Buttons are the persona's choice.** e.g. ["Yes", "No", "Wash the dog"],
or ["Accept", "Postpone", "Refuse"] for a reminder. No buttons given:
a single "Okay".

**The answer goes to the persona, not to code.** Pressing a button sends
that persona a turn from the hub: "The owner pressed Wash the dog on your
alert Turtles! (sent 4:12 PM)." The persona speaks in reply. Postpone needs
no special code: the persona asks for a new day and time. Goal: keep the
persona up to date ("Sal, what did I just do?"). The answer also stays in
the persona's conversation history.

**Alert states.** open (shown, waiting for a button), answered (a button
was pressed, and which), missed (see below).

**Missed.** An alert still open when the hub stops, or found open at
startup, is shown again marked "missed, sent Sunday 4:12 PM". An open
alert unanswered for 5 minutes is re-announced: notification again and
the window brought forward, every 5 minutes until answered (owner: a
"leave right now for that appointment!" alert must retry soon, not later).

**Storage.**
- `~/.config/persona/alerts.json`: the open alerts, and the answered ones
  from the last 7 days (for debugging and life-log review). Not
  state.json, which holds settings and is overwritten on save.
- `logs/alerts.log`: one line per event (sent, re-announced, answered,
  missed), kept forever.
- At startup the open alerts are reloaded and shown again.


## Known limit

Alerts work only while Persona is running on a machine that's on. If it
is off when an alert is due, the alert shows as missed at the next start.
Keep a phone reminder as backup for appointments that matter.


## Decided 2026-12-06, for step 2

- **A button press counts as the owner saying that word.** The chat
  shows the word as the owner's bubble; the persona gets the word plus
  which alert it answers. It also starts a conversation with that
  persona, as naming it does.
- **Persona not in the room:** it comes into the room, and things work
  as normal.


## Undecided / later

- **Speaking a button's name to press it.** Owner's idea; not simple:
  "Okay" and "Yes" are everyday words, so "okay" said to Hal could
  silently answer Sal's alert. Needs rules first (e.g. only an exact,
  whole recording; only while the alert window is in front).
- **Shorter time answers.** Sal answers "What time is it?" with the time
  and the full date. Owner content for now; later maybe say only the
  time when the date came up in the last few turns.

- Grouping repeated desktop notifications if a persona sends many.
- A persona-editing UI for the tools lists.
- Timers (step 3) will deliver their prompt to the persona through the
  same hub-to-persona turn the button answers use.


## Where it stopped (2026-12-06, evening)

Built and tried live by the owner, on branch `time-awareness` (pushed,
not merged; owner wants it kept on the branch for now):
- Step 1: the alert store, alerts.json + logs/alerts.log, the hub routes
  and the "Alert from Sal" window. Buttons answer and remove cards; the
  window closes when the last one is answered.
- Step 2: a button press reaches the persona as if the owner said the
  word. reply_as() holds one persona's whole reply (moved out of
  converse(), unchanged); deliver_to_persona() is the second door
  (joins the room, starts a conversation, waits on reply_lock).
  Tested with alerts sent by curl, posing as Sal.

Next: step 3, the `popup` tool, so a persona sends alerts herself; then
step 4, missed alerts at startup and the 5-minute re-announce. Then
timers (step 3 of the time-awareness note).


## Build order (one commit each, test the hub alone first)

1. Alert store (persona_popup.py) + alerts.json + alerts.log, the hub
   routes, and the window page with buttons. Test with curl, no tool yet.
2. Button answers become a turn for the persona, who speaks.
3. The `popup` tool in persona_tools.py; run_tool_call passes the persona
   name to the tools that ask for it (a flag in the TOOLS entry). Add the
   tool to the four personas' tools lists.
4. Startup: reload open alerts, show them as missed; the 5-minute
   re-announce.
