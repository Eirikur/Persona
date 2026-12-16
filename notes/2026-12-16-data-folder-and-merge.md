# 2026-12-16 — Dropped files leave the repo; merge plan

## Done today (on time-awareness)

- ebb9987  CONFIG_DIR and DATA_DIR in persona_schemas.py name every folder.
- fba2ef7  persona_install.sh makes ~/.config/persona and
           ~/.local/share/persona/dropped/{voices,fonts} before the first run.
- c1e57e8  New drops are saved in DATA_DIR/dropped/ and stored in state.json
           as "dropped/voices/..." and "dropped/fonts/...". The hub gives
           speech output the full path and serves fonts at /dropped/.
- 36baf7a  SETUP_DIR is named from CONFIG_DIR too.

One-time move (outside git, done by hand with the hub stopped):

- audio/dropped/* (21 files) -> ~/.local/share/persona/dropped/voices/
- fonts/dropped/* (66 files) -> ~/.local/share/persona/dropped/fonts/
- state.json and setups/test.json: "audio/dropped/" -> "dropped/voices/",
  "fonts/dropped/" -> "dropped/fonts/". Backups: *.bak-2026-12-16.
- Removed the empty repo folders and the unused ~/.config/persona/assets/.

Tested live: all five persona fonts load from /dropped/fonts/ (screenshot);
speech output spoke with Major's moved voice.

Left for later: persona_side_window.py and persona_latency_bench.py still
build ~/.config/persona paths themselves.

## Why merge now

state.json is shared by every branch. A branch without c1e57e8 looks for
dropped fonts and voices in the repo, where they no longer are (no crash;
they fall back to defaults). main must have this change.

## Where things stand

- main is 5 commits ahead of origin/main (unpushed). Those 5 are copies of
  branch commits (same titles, different ids), plus d9838be already pushed.
- time-awareness is 14 commits ahead of origin/time-awareness.
- The branch also carries everything not yet on main: time line, pop-up
  alerts, research files, failed-model-call reporting.

## Two ways, both tried in a throwaway worktree

A. Cherry-pick only the 4 folder commits onto main.
   One conflict in persona_schemas.py: main has no ALERTS_FILE or
   RESEARCH_DIR yet, so those lines are left out there. Result is a main
   that has never been run as such.

B. Merge the whole time-awareness branch into main.  (Recommended)
   One conflict, one line in persona_tools.py research(): keep the branch's
   `"found": False`. main then equals what has been running live.

## Steps for B

1. git switch main
2. git merge time-awareness; resolve persona_tools.py with the branch's line.
3. Import check, restart only the hub, check fonts and a reply.
4. Commit the merge.
5. Push main and time-awareness — only if the owner says so.

## Later the same day: names without timestamps (0fdbdcc)

A drop is now saved as <persona>-<kind>_<original name>, e.g.
major-voice_BontempsS3-last-part-full-enhance.wav or
sal-font_Illusion-Regular.otf. <persona> is the shown name in lower case
("sal", not "default"). The same file dropped again replaces its copy.
Speech output keys its voice cache by file and change time, so a
replaced sample is prepared again (tested: Sal, then Major, same path;
owner to confirm by ear).

Pruned by hand, hub stopped: kept only the files state.json uses (2
voices, 5 fonts), renamed to the new form, paths rewritten in state.json.
Everything else (19 voices, 63 fonts incl. 2 test fonts, the "test"
setup and its backup) moved to ~/.local/share/persona/pruned-2026-12-16/
for the owner to look through and delete. Backup before the rename:
~/.config/persona/state.json.bak-2026-12-16-names.

Next, not started: each persona gets its own folder, e.g.
DATA_DIR/personas/hal/{voices,fonts}.
