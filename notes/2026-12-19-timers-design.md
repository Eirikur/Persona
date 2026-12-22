# 2026-12-19 — Timers: design

Step 3 of the order in notes/2026-12-05-time-awareness-design.md. Builds
on the pop-up alerts (notes/2026-12-06-popup-alerts-design.md).
Decided with the owner on 2026-12-19. Steps 0-3 built by 2026-12-21.


## Where things stand

- Built and merged: the alert store, the "Alert from <persona>" window,
  button answers reaching the persona (deliver_to_persona()).
- NOT built: the `popup` tool itself. The live test was a curl call
  posing as Sal. No persona's tools list has it.
- NOT built: missed alerts at startup, the 5-minute re-announce.


## Accepted decisions (owner, 2026-12-19)

1. **Order:** the `popup` tool first (with the plumbing that tells a tool
   which persona called it), then timers on top of it.
2. **Timers live in the hub**, not in at/cron/systemd. Whatever fires
   must end in deliver_to_persona() inside the hub, so an outside
   scheduler would only curl back in, fail while the hub is down, and
   split the truth in two. No new install dependency.
   - New file persona_timers.py, shaped like persona_popup.py: add,
     cancel, list, load, save.
   - Saved in `~/.config/persona/timers.json` (NOT state.json, which the
     hub overwrites on save; this replaces decision 3 of the 12-05 note).
   - One line per event in `logs/timers.log`.
   - Each timer stores its due time as wall-clock local time. One checker
     thread wakes every ~20 s and fires what is due. No threading.Timer
     per timer: its monotonic clock stops during suspend, so timers would
     fire late after sleep. The same loop covers "fired late because the
     hub was down" at startup.
   - Later, maybe: systemd WakeSystem= to wake a suspended machine for an
     appointment. Not now.
3. **Both kinds of time:** `at` ("YYYY-MM-DD HH:MM" local) or
   `in_minutes`. Exactly one is required.
4. **Repeating now:** optional `repeat_minutes`. Repeats of whole days
   step by calendar day in local time, so "daily at 2 PM" stays at 2 PM
   across daylight-saving changes. System's periodic checks come later;
   Sal tests repeating with "every five minutes, ...".
5. **A fired timer starts a conversation only if the persona speaks or
   sends a pop-up**, not if it answers `[quiet]`.


## What the persona sends

```json
{"name": "set_timer",
 "arguments": {
   "at":   "2026-12-22 15:00",
   "note": "Remind the owner to leave for the dentist (appointment 3:30). Use a popup with buttons Leaving now / Postpone / Cancelled."
 }}
```

Optional: `"in_minutes": 10` instead of `at`; `"repeat_minutes": 5`.

Tool result, which the persona reads back so the owner can check it:

    Timer 7 set for Tuesday, December 22, 2026, 3:00 PM EST (in 3 days, 1 hour).

`list_timers` returns one such line per timer of the calling persona.
`cancel_timer` takes `{"id": 7}`.


## What the persona receives when it fires

    [Timer 7 — you set this on Saturday, December 19, 1:55 PM, for Tuesday,
    December 22, 3:00 PM. It fired on time.]
    Your note: Remind the owner to leave for the dentist (appointment 3:30).
    Use a popup with buttons Leaving now / Postpone / Cancelled.
    First decide whether this still needs doing. Then speak, send a popup,
    or both. If nothing needs saying, reply only: [quiet]

Late: "It is 2 hours 10 minutes late — Persona was not running at 3:00 PM."
Postpone needs no code: the button answer reaches the persona, who asks
for a new time and calls set_timer again.


## Changes needed in the hub

- deliver_to_persona() hardcodes `speaker="you"`; a timer needs its own
  speaker in the chat ("⏰ Sal's timer 7").
- deliver_to_persona() always starts a conversation; for timers, only
  after a reply that isn't `[quiet]`.
- Catch `[quiet]` before it becomes a bubble or speech.


## Casual speech ("Lunch with George Wednesday?")

The owner's old assistant (~/Projects/j/jt.py: APScheduler + sqlite job
store, parsedatetime, "time words" stripped by hand) used terse
Newton-style entries. The owner is happy to drop that parser: the LLM
reads the phrase, and a prompt paragraph teaches it the owner's
shorthand. jt.py's self-test phrases become our test set:

    0300 a simple item
    meet Joe on Wednesday
    1400 daily hydrocortisone
    hourly test alert
    every 5 minutes stretch
    cancel hourly alert
    Lunch with George Wednesday?

Open: where the shorthand paragraph lives (set_timer's description, the
Al template, or Sal's prompt.md), and the rule for a missing time
(guess and read back vs ask).


## Shared prompt files (owner, 2026-12-19)

- A `shared/` folder: every `.md` file in it is joined into EVERY
  persona's prompt, in name order, after the template and before the
  time line (the time line stays last for provider caching). For general
  intelligence and human-interface text all personas share. First file:
  `shorthand.md`. Al's template can't do this: only Sal and Hal have a
  `template` file.
- Always-included files cost context every turn. They are an organizing
  win, not a context win. Shorthand must be always included: spotting
  shorthand is what the rules are for.
- Later: on-demand notes (an index line per file in the prompt + a
  `read_note` tool, like read_research), for about-me facts. Saves
  context; no front-end LLM needed.
- Location (owner, 2026-12-19): `~/.config/persona/shared/` — hand-written
  settings-like text, kept out of the repo because about-me material is
  private and git history is forever. Moving `personas/` itself out of
  the repo is a later, separate step.
- Bookmarked: an easy way to create a persona from only a text prompt.
  Later; smarter things after that.


## Where it stopped (2026-12-22) — done, merged to main

- **Missed alerts + re-announce** (36f842f): alerts open at hub start are
  marked "Missed — sent ..." and shown again 20 s later; any open alert is
  re-notified and brought forward every 5 minutes until answered.
- **Wake-up** (c06288d, persona_wake.py + persona_wake.sh): the hub keeps
  one systemd user timer, persona-wake.timer, 2 minutes before its soonest
  timer that wakes Persona (one-time, or repeating daily or less often;
  owner: morning pills and evening pills are two daily timers). It starts
  Persona only if the hub is down. Tested: Persona stopped 16:37:35,
  started by systemd 16:39:33, timer fired on time 16:41:33.
  Not covered: a suspended machine (WakeSystem=), being logged out.
- **Merged** `timers` into `main` (fast-forward), plan in
  notes/2026-12-22-merge-timers.md.
- **Later, if wanted:** shorthand test script (old step 5); a Timers tab;
  mem0 learning actions from the tool log.


## Where it stopped (2026-12-21, afternoon) — step 4 done, in daily use

- **Step 4 built:** set_timer / list_timers / cancel_timer for Sal and Hal
  (6ceae0c). A persona sees and cancels only its own timers. Results read
  times as spoken ("today at 12:17 PM", "Wednesday at 11:30 AM", the date
  only beyond a week; 71d1450) and put the note before the time, and
  list_timers says to trust the list over memory (e7a40b5).
- **Owner tested live, all passed:** "remind me in two minutes", "Lunch
  with George Wednesday?", "every five minutes, stretch", cancel by name
  ("cancel George" -> list_timers, cancel_timer), "what timers do I have?".
- **Owner decision:** timer turns stay out of mem0 and overhearing
  (private to owner and persona); popup answers ARE saved (long-term
  record of what the owner decided).
- **Reply cleanup** (3a7027b): every reply loses U+202F / U+00A0 / U+2011
  look-alikes, markdown bold and citation marks like 【1†L8-L11】.
  Speech says clock times as times (84d0aa8): "12:23" had become "12,23".
- **mem0:** test memories deleted again (68 -> 56). Known gap: "Agent set
  X" memories outlive a timer that fires or is cancelled outside
  conversation.
- **Next (owner's choice, none urgent):** step 5 shorthand test script;
  step 6 missed alerts at startup + 5-minute re-announce (appointments
  depend on it); a Timers tab; mem0 learning actions from the tool log;
  merge `timers` into main and push when the owner says.


## Where it stopped (2026-12-21, noon)

Branch `timers`, not pushed. Persona running with speech.

- **Built + committed, steps 0-3:**
  - 1c31d3f shared prompt files; shorthand.md reworded, honesty.md holds
    (2026-12-21 test 5: Sal says she can't set reminders yet).
  - 4761405 `popup` tool (Sal, Hal, System, Major); tools may ask for
    the calling persona's name (`needs_persona`).
  - 4364d41 UI launcher closes only Persona's own windows by exact title
    (it had killed Claude Code's terminal).
  - Alert window: 1200 px, fonts 24/25/22 (9fbad79); opens on 127.0.0.1
    because Chromium zooms localhost to the chat's 250-300% (0a651e8).
    Chat bubbles 14/13 px (0d1ded4).
  - e13da09 step 2: persona_timers.py, timers.json, timers.log, checker
    thread, curl routes POST /timers, GET /timers/{persona},
    POST /timers/cancel/{id}.
  - c36f49e step 3: fired timer -> deliver_to_persona(), speaker
    "⏰ Sal's timer N", `[quiet]` kept in replay but not spoken, no
    conversation unless she speaks. Timer turns not overheard, not saved
    to mem0 (owner to confirm). First check waits 30 s after startup.
    Tested live: quiet, speaking (+ her own popup), 1-minute repeat x2.
- **Seen once:** gpt-oss-120b wrote junk before a good line after a
  popup tool call ("Your reminder reminder? Looks **…??…"). Not repeated
  in the retest. If it recurs: gpt-oss may need its reasoning passed back
  in tool rounds; or the LLM text filter bookmark.
- **mem0:** 14 test memories deleted 2026-12-21 (70 -> 56).
- **Next:** step 4, the set_timer / list_timers / cancel_timer tools.
  Then step 5 (shorthand test script), step 6 (missed alerts at startup,
  5-minute re-announce).


## Where it stopped before (2026-12-19, morning)

Branch `timers`, not pushed. Persona running text-only (--no-voice).

- **Built + committed:** step 0, shared prompt files (1c31d3f).
- **Outside the repo**, in ~/.config/persona/shared/:
  - shorthand.md: the paragraph above. Live test: Sal read "Lunch with
    George Wednesday?" and "lunch george thursday" correctly (day, noon,
    reminder 11:30).
  - honesty.md: "Only say you did something ... if a tool call for it
    just succeeded." Added because Sal claimed "I've set a reminder"
    with no timer tool. It did NOT stop her on the retest: replay held
    her earlier claim, mem0 had saved "The agent set a reminder ..." as
    a fact, and shorthand.md's "read back what you set" outweighed it.
- **Cleaned:** the 4 lunch memories deleted from mem0 (46 → 42); hub
  restarted to clear replay.
- **Next, waiting for the owner's yes:** reword the end of shorthand.md:

  > With no time, guess a sensible one (lunch = noon), with a reminder
  > early enough to get there, usually 30 minutes before. If you have
  > the set_timer tool, set it and read back the day and time the tool
  > reports. If you don't have it, say you can't set reminders yet, and
  > tell the owner the time you would have set.

  Then one fresh retest ("Lunch with George Wednesday?"), delete any
  new test memories from mem0, and on to build step 1 (popup tool).
- **Bookmark:** mem0 saves what a persona *claims* it did. Actions
  should come from the tool log, not the persona's words.


## Build order (one commit each, test the hub alone first)

0. `shared/` prompt files, joined into every persona's prompt.
1. `popup` tool; run_tool_call passes the persona name to tools that ask
   for it. Add to Sal, Hal, System, Major.
2. persona_timers.py + timers.json + timers.log + checker thread; fire by
   curl-made timers, no tool yet.
3. Firing through deliver_to_persona(): timer speaker, `[quiet]`,
   conversation only on a real reply.
4. set_timer / list_timers / cancel_timer tools. Sal tries "every five
   minutes".
5. Shorthand prompt paragraph + the test set above, as a script.
6. Pop-up step 4 (missed alerts at startup, 5-minute re-announce) —
   appointments depend on it.
