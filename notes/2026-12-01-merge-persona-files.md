# 2026-12-01 — Plan: merge persona-files into main

Written before merging, for the owner to approve. Nothing done yet.


## Why now

- The owner has used Sal a lot on the new prompt files and considers the
  prompt-files and templates work tested (2026-12-01).
- The one known gap, Hal having no tools, needed no code: Hal's `tools`
  in `~/.config/persona/state.json` now match Sal's (`news_read`,
  `research`). Edited 2026-12-01 while Persona was stopped on strix.
  Backup of the old file in the session scratchpad. Not yet tried live.
- The next piece of work (per-persona mem0 IDs) should start from main,
  not stack on an unmerged branch.


## Where the branches are

- `main` and `origin/main`: db8a5fd.
- `persona-files` and `origin/persona-files`: f94b997, 13 commits ahead.
- main is an ancestor of persona-files, so this is a **fast-forward**: no
  merge commit, no conflicts possible.
- The 13 commits include, besides prompt files and templates, the
  2026-11-29 work done on tma-1: `persona_install_units.sh`, the
  ReSpeaker-only udev trigger, the Hugging Face login warning,
  `MAX_SPOKEN_MODELS` 3 → 8, and the audio-devices and new-models notes.
- No new `state.json` fields (only constants in `persona_schemas.py`), so
  no state-file drift between the branches.


## Steps

1. `git status --short` — no tracked changes (untracked files stay as
   they are).
2. `git switch main`
3. `git merge --ff-only persona-files`
4. `git push origin main`
5. Check: `main`, `origin/main` and `persona-files` all at the same commit.
6. Keep the `persona-files` branch for now; delete it later if wanted.


## After the merge

- Start Persona from main and ask Hal something that needs research;
  Backstage should show `news_read` and `research` on his turn.
- Then a new branch, `mem0-layers`, for per-persona mem0 IDs.


## Undo

Before the push: `git switch main && git reset --hard db8a5fd`.
After the push it's still a fast-forward, so the same reset plus
`git push --force-with-lease origin main` would undo it, but only with the
owner's say-so.
