# 2026-12-22 — Merge plan: `timers` into `main`

Owner asked for it on 2026-12-21 ("next time") and again 2026-12-22.

## Where things are

- `main` = `origin/main` = 6d74bc4 ("Cleaned-up *.txt notes into next-steps dir").
- `timers` is 22 commits ahead of `main`, and `main` is an ancestor of it:
  a **fast-forward**, no merge commit, no conflicts possible.
- 15 files changed, about 1450 lines added.
- Untracked and NOT part of this: `persona.log`, `prompts/`. Left alone.

## What `timers` brings

- Shared prompt files (`~/.config/persona/shared/*.md` in every prompt).
- `popup` tool; tools may ask for the calling persona's name.
- UI launcher closes only Persona's own windows (it killed Claude Code).
- Alert window 1200 px, larger fonts, opened on 127.0.0.1 (its own zoom);
  chat bubbles 14/13 px.
- Timers: persona_timers.py store + checker, firing to the persona
  (⏰ speaker, `[quiet]`), set/list/cancel tools for Sal and Hal.
- Reply cleanup (look-alike spaces/hyphens, bold, citation marks);
  clock times spoken as times.
- Missed alerts at startup + 5-minute re-announce.
- Wake-up: systemd starts Persona 2 minutes before a timer (persona_wake.py).

## Steps

1. `git status --short`: only the two untracked items above.
2. `git checkout main`
3. `git merge --ff-only timers`
4. `git push origin main`, and `git push origin timers` so the branch is
   on GitHub too.
5. Back to `git checkout timers`? No: stay on `main`; `timers` is done.

Persona keeps running through this: the fast-forward leaves the working
files exactly as they are now, so no restart is needed.

## Not part of this merge

- `~/.config/persona/state.json`: the timer tools were added to Sal's and
  Hal's tool lists by hand on strix. z800 needs the same: add
  `set_timer`, `list_timers`, `cancel_timer` (and `popup`) to its
  personas' tools, with its hub stopped.
- `~/.config/persona/shared/` (shorthand.md, honesty.md) is outside the
  repo; copy it to z800 by hand if wanted there.
