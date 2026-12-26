# 2026-12-24 — Ideas: a coding-terminal tool, and introspection

A talk, not a plan. **Nothing here is built or approved.** The owner is not
asking for either soon.

## Background: coding agents in Persona

The owner first imagined a coding agent as a persona in the chat ("Cody").
Conclusions from the talk:

- Most coding agents can run headless and stream events, so the terminal is
  only one front end. Candidates: Claude Agent SDK (Python, permission
  callback), `claude -p --output-format stream-json`, OpenHands (REST/
  websocket, Docker, any model). Pi may have a JSON/RPC mode (unchecked).
- The owner's verdict: the chat window wasn't designed for intense technical
  work, so an agent in the chat isn't the goal for now.
- If it comes back: approvals by button (never a spoken "yes"), the agent on
  its own branch or worktree, alert when done, speak only summaries.

## Idea 1: a tool that opens a coding terminal

"Sal, open Claude Code in Persona" → a terminal opens in the project folder
with `claude` (or Pi) running. The owner said this "would satisfy me today".

- **Tracking, systemd-style:** start the terminal with `systemd-run --user
  --unit=persona-coder-<project>`. Then `systemctl --user list-units
  'persona-coder-*'` lists open sessions; Sal could answer "what's open?".
  Check first: mate-terminal may hand the window to a factory process and exit
  (maybe `--disable-factory`), which would hide it from systemd.
- **Projects from a fixed list** (Persona, claude-tools, ...), never a spoken
  path: a misheard name gets "I don't know that project".
- **Undecided:** a persona tool, a hub phrase ("open Claude Code", per the
  hybrid-shortcuts rule for windows), or both.
- Add the new window title to persona_ui_launcher.sh only if Persona manages
  it (see the launcher-closed-Claude-Code fix, 4364d41).

## Idea 2: introspection (Emacs, Reaper, Lisp-machine spirit)

Personas able to look inside Persona. The owner's favorite part: **System or
Hal reading the Trace or the logs** to answer "why didn't Sal answer just
now?".

- **Already there:** FastAPI's `GET /openapi.json` lists every route with its
  docstring, the hub's own `describe-function`.
- **First use cases:** "System, is everything healthy?" runs the Test tab's
  checks; "System, why didn't Sal answer?" reads the Trace and logs.
- **Walls against prompt injection** (the real risk: instructions hidden in
  web pages or research answers):
  - read-only first: GET routes and the Test tab checks only;
  - an allowlist table of callable routes, not all routes;
  - only personas that don't read the web (System), not Sal or Hal while
    they have research tools — open question, since the owner suggested Hal;
  - any change of state needs a button press in an alert window;
  - every call shown in Backstage.
- **Possible shape:** offer the allowlisted routes as an MCP server. System
  could use it, and so could Claude Code from the terminal (run checks, read
  state) instead of curl and log greps.

## Idea 3 (added 2026-12-26): System runs a status script

The owner came across a small standalone Bash "system info" script
(https://dev.to/beta_shorts_7f1150259405a/building-a-system-information-fetch-tool-in-bash-56h0).
It's no more advanced than the owner's .bashrc, but its being a separate
script is what made it interesting. Not a great fit as it stands; it could be
a seed to improve over time.

- **What it prints:** CPU model (/proc/cpuinfo), load (top or uptime), memory
  used/total (free -m), disk use of / (df -h), local IP (hostname -I). It takes
  no arguments, needs no root, and makes no network calls.
- **The idea:** "System, how's the machine?" runs a script like this and
  answers from its output. That fits System's role (OS monitoring and
  history).
- **What it needs:** a command-execution tool. That's the part to be careful
  with, even though System has no web exposure:
  - run **named scripts from a fixed folder** only, never a command line
    written by the model;
  - no arguments at first, or only from a fixed list;
  - read-only scripts, a time limit, and output capped in size;
  - every run shown in Backstage, as with Idea 2.
- **Over time:** add Persona's own facts (services up, GPU/ROCm memory, the
  loaded LLM, mic present), the things .bashrc can't know. That brings it
  close to Idea 2's "System, is everything healthy?".

## Related

- The owner wants to be more proactive about **tool security** in general;
  today prompt injection is contained only because it's isolated in tools.
- Guest personas idea (memory), vector search idea (Plex-o-pedia, memory).
