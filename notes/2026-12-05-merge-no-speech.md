# 2026-12-05 — Merge no-speech (and mem0-layers) into main

## Why

The owner wants to start a different kind of feature from a clean main,
with nothing half-finished living only on a branch.

`no-speech` was made from `mem0-layers`, so one merge brings in both:

- mem0 layers steps 1–3 (82f493b, 7ba70c6, 67be04e, c2b7927)
- text-only install `--no-speech` and the merlot notes (c714c4c, 4dc1027,
  4ed67ab)

Testing: `--no-speech` was used for real on merlot in the hospital and
worked. mem0 layers steps 1–3 were tested live on 2026-12-01. Not fully
tested: speech on merlot (see notes/2026-12-02-merlot-text-only.md).


## Plan

1. Check: main is an ancestor of no-speech, and main matches origin/main
   (dadc97b). Both true on 2026-12-05.
2. Commit this note on no-speech.
3. `git checkout main` and `git merge --ff-only no-speech`.
4. `git push origin main`, and push `no-speech` so it has a GitHub copy.
5. Check: `git rev-parse main origin/main` are the same.


## Undo

Before pushing: `git checkout main && git reset --hard dadc97b`.
After pushing, nothing is lost either way: the branches still hold the
commits.


## Still open after the merge

- mem0 layers step 4: shared / Sal tags in the Memory window.
- Startup defaults: mem0 on, Sal alone, open mode, start muted.
- merlot: per-machine STT_MODEL before speech; HEARING lights up on a
  text-only machine.
