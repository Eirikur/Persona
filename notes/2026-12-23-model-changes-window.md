# Model changes: bubble lines, Models window, missing-model alert (2026-12-23)

Branch `model-changes`, made from `personas-tab` (the Use button needs its
`POST /persona/{name}/settings`).

## The owner's wish (agreed 2026-12-23)

- When System's new-models line overflows ("... and 30 more"), a window
  pops up with each provider's full model list, by provider. New models
  **bold**, gone models ~~struck through~~.
- No window when nothing overflows: the bubble just lists the new models one
  per line instead of one long sentence.
- Gone models are not saved anywhere: "gone" is only this startup's
  comparison of the kept list with the fresh one.
- A model a persona uses that has gone: an alert, with a fix.

## Design

1. **Bubble lines.** `announcement()` keeps its spoken sentence; a second
   text, one model per line, goes to the bubble (`say(..., shown=...)`).
   Persona bubbles get `white-space: pre-line`, so line breaks show. This
   also shows line breaks in ordinary replies (lists in research answers);
   one CSS line to undo if unwanted.
2. **Gone models + glitch guard** in `check_providers()`: gone = kept minus
   fresh. If a provider answers OK with an empty list, or one much shorter
   than the kept one, treat it as a failed check: keep the old list, no
   new/gone report (a false "your model is gone!" teaches ignoring alarms).
   The latest comparison stays in the hub's memory; `GET /models/changes`
   serves it.
3. **Persona Models window** (`persona_models.html`), opened beside the chat
   like the Data and Research windows, only on overflow. System adds "the
   full list is on screen". Per provider: a count line ("456 models: 30 new,
   10 gone"), then every model in name order, new bold, gone struck through
   in their old places. Title "Persona Models" goes on the launcher's list
   (persona_ui_launcher.sh) and the hub's side-window list.
4. **Missing-model alert**: for each persona whose model has gone, a System
   alert window: "Hal's model X is gone from OpenRouter." Buttons: **Use Y**
   (the closest new name, if one looks like a rename), **Open Personas tab**,
   **Okay**.

## Steps, one commit each

1. Bubble lines.
2. Gone models, glitch guard, `/models/changes`.
3. The Models window and opening it.
4. The missing-model alert.

## Decided while building step 4

- An alert can carry **actions** (persona_popup.add_alert): per button,
  what the hub does. An answered alert with actions goes to
  do_alert_action() in the hub, not to a persona. Persona alerts unchanged.
- "Looks like a rename": difflib.get_close_matches with cutoff
  RENAME_LIKENESS = 0.8 among the provider's new models.
- Use button = apply_persona_settings(), the same code as Apply.
- Open Personas tab = raise the chat window, then the hub's
  "show_personas" event picks the persona on the Personas tab.

## Where it stopped (2026-12-23)

All four steps built and tested live, commits 07887b8, 2bfc60a, 135a6c6
and the step 4 commit. Tests planted changes in the kept OpenRouter list
(it rewrites itself at the next check) and put House and Major on a
made-up model, restored afterwards; state.json compared equal.

Review fixes afterwards:

- Glitch guard: an empty list is always a glitch; the 50% rule only for
  kept lists of SHARE_RULE_FROM (20) or more, so deleting two of
  Lemonade's three models is believed.
- Models page asks the hub again whenever its window comes forward.
- raise_chat_window() and the launcher know every tab's title (the chat
  window's title follows its tab), exact matches only (wmctrl -F).
- Use button: same variant only (":batch" etc.); a name that extends the
  gone one wins, else difflib at 0.8.
- The alert fires once, at the check where the model disappears.
