# 2026-12-24 — Mic direction: telling the owner from others in the room

Branch `mic-direction` (from `model-changes`), not pushed.

## Built

- `tests/measure_mic_direction.py` (06914c2, ca3382b): seven phases, results in
  `logs/mic_direction_measure.json`.
- `persona_mic_direction.py` + speech-in (d073cc6): DOA_VALUE read 10 times a
  second while recording; speech angles go to the hub as `directions`.
- `persona_owner_direction.py` + hub + page (d04f896): the bubble reads
  "you · 182°" or "other? · 112°" (dim). **Label only, nothing blocked.**
  Settings: OWNER_DIRECTION 180, OWNER_SECTOR 35, OWNER_SHARE 0.3,
  FEWEST_READINGS 5. `logs/hub.log` has "heard from: ..." with the share.

## Measured

- Mic centered in front of the owner. Owner 170-189°, swings wider sitting
  upright and close; reclining steadies it.
- Partner moves around: 65-114° and 270° seen today. "Outside the owner's
  sector" is the test; there's no fixed sector for anyone else.
- Room noise near 140°. Speakers are near the owner's direction, so Sal's
  voice is left to the echo check.

## Live results

- Partner's lines labelled "other?" with 0-20% in sector; owner's lines 32-79%.
- **Gap:** when the partner jumps in without a pause, both voices land in one
  recording, which gets one verdict ("you · 187°", 79%), so her words pass.
  The angles in time order show the change plainly (a 3 s run at 270° inside
  187°).

## Next (decided)

1. Use normally for a while, read the "heard from" lines, adjust the sector,
   then switch on blocking (an "other?" line skips commands, personas, replay
   and mem0; stop words still work from anywhere).

## Bookmarked (owner likes it, not designed)

- **Split a recording by direction.** Whisper word times (faster-whisper
  `word_timestamps`) matched against the angle times; cut the transcript where
  the direction jumps for about a second or more. The owner's part goes on;
  the rest shows as an "other?" bubble.

## Uncommitted

- `persona_chat.html`: one CSS line, `.state-label.live::before { display:
  inline-block; }`, so a muted HEARING shows "· HEARING" struck through
  instead of "— HEARING". Not tested yet; owner hasn't decided.
