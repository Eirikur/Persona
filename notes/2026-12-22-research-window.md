# 2026-12-22 — Research window and links (branch `research-window`)

Built and owner-tested today; merged to `main` (fast-forward) and pushed
on the owner's "commit and push".

## What it does

- **show_research** (tool, Sal + Hal): opens "Research from Sal" beside the
  chat window with the whole saved research result: question, answer
  (bold drawn bold), numbered sources, every address a link. 18 px,
  127.0.0.1 for its own zoom. persona_research_window.py, persona_research.html.
- **open_source** (tool, Sal + Hal): "open number 5" / "open 2 and 7"
  opens sources by number from the research in the window (else the
  newest), at most 5. Links (tool or click) go through the hub's
  `/open_link`: xdg-open (default browser, Firefox here), given 3 s to
  fail; the topmost Firefox window is raised (wmctrl); the page is fetched
  once, and 404/410 or an unreachable site is passed to the persona.
  403/429 are not reported (bot refusals, false alarms).
- **Window phrases** caught by the hub before dispatch: "open backstage /
  the data / memory" (added because open_source made Sal claim them) and
  "close backstage / the data / memory / the research".

## Decisions

- Owner: hub shortcuts for things a persona can't know about (windows,
  system); a persona's tool where it has the context. "Open research" is
  Sal's, no shortcut. "Content with this hybrid situation."
- Firefox is raised, not moved to the centre.

## Not part of the repo

- state.json on strix: show_research and open_source added to Sal's and
  Hal's tools (hub stopped). z800 needs the same by hand.

## Known gaps

- What the research window shows is not kept over a hub restart.
- A "open the data from source 3" sentence would open the Data window.
