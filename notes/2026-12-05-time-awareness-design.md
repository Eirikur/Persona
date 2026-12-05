# 2026-12-05 — Time awareness and timers: design talk

Branch `time-awareness`, made from main (c10209a). Nothing built yet.
This note is a design discussion; it does not authorize implementation.


## The problem

- Sal can't answer "What time is it?" Nothing in the prompt says the time
  (checked: no date or time in persona_prompts.py or persona_schemas.py).
- Hal can't be asked "In 10 minutes, do X and let me know."
- The only way to reach the model is the prompt, on every provider,
  including remote OpenAI-style APIs.


## Accepted decisions (owner, 2026-12-05)

1. **Telling the time: a line in the prompt**, filled in by Python on every
   reply, e.g. "The local time is 12:02 PM." Put it at the end of the
   prompt, so the unchanging start can still be cached by remote providers.
   On by default for every persona, with a per-persona setting to turn it
   off.
2. **Timers are tools.** The persona sets one with a delay and a prompt
   written to its future self, saying what to do when it fires. The hub
   gives each timer an ID. When it fires, the hub sends that prompt to the
   persona that set it.
   - Same shape as Claude Code's own ScheduleWakeup (delay + prompt).
   - Tool names to settle: set_timer, list_timers, cancel_timer.
   - "Can set timers" = the timer tools are in the persona's existing
     `tools` list. No new setting needed for that.
3. **Timers are saved in state.json.** At startup the hub checks for timers
   that expired while it was down, and fires them (saying they are late).
4. **No action tools yet.** Hal can't check a build; there are no local
   action tools. Timers deliver a prompt, nothing more. "Check the build"
   waits for a tool that can see a build.
5. **System checks on things periodically** with a repeating timer, using
   ordinary tools to look. No dedicated monitoring code. (So a timer may
   repeat; how to say that is still open.)


## Undecided ideas

- **Two kinds of alert:** persona-only (a wake-up prompt the user never
  sees) and persona-to-user (the persona decides to tell the owner). Is the
  kind chosen when the timer is set, or does the persona decide when it
  fires?
- **User-alert pop-up.** Speech may not be enough, or not available (merlot
  is text-only). A pop-up window the persona can title and fill. Existing
  pieces to build on: bubble alerts (wmctrl raise + notify-send) and the
  side windows (data, backstage, memory). Owner likes alerts with a
  one-press fix.
- **Alert content in the persona's context.** What an alert said should
  later be part of what the persona knows. It has to go in the prompt,
  probably like replay/overhearing does. No immediate need; it makes sense
  to have.
- **Pushed prompts to System** about things that generate alerts (as well
  as her periodic checks). Source and form not discussed.
- **A fired timer is a new input source.** Today every input starts with
  the owner or the mic. A timer prompt must skip named-mode routing and go
  straight to its persona. Where it fits in dispatch is open.
- **Times in the conversation history**, so a persona can tell "you said
  that two hours ago." A possible second time setting.
- Unique IDs: a simple counter saved with the timers is probably enough.


## Research

Sal's Perplexity research (HermesAgent and others) suggested plain Python
timers producing the timer-expired prompt. Nothing beyond what's above.


## Not built

All of it. Suggested order when the owner says go, one commit each:
1. Time line in the prompt, with its per-persona setting.
2. Timer tools + hub timer list in memory, firing a prompt to the persona.
3. Save timers in state.json; startup check for expired ones.
4. Alert kinds and the user pop-up.
