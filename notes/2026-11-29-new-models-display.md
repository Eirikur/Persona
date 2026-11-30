# 2026-11-29 — New-model announcements: readability, and a Models page

An idea from the owner, to discuss in a later session. Nothing designed or
built yet, and the UI is not settled.


## Where things stand

- When a provider has models Persona hasn't seen before, System announces
  them. The sentence is built by `announcement()` in
  `persona_model_lists.py` and called from `persona_hub.py` (around
  line 783), e.g. "New models a, b, c seen at provider Cerebras, and 4 more."
- `MAX_SPOKEN_MODELS` went from 3 to 8 on 2026-11-29 (commit b64670a).
  That was deliberate: the owner wants to see more of the new names.
- The same sentence is spoken and shown in the chat bubble. With up to 8
  model names joined by commas, the bubble is one long hard-to-read line.


## What the owner wants

- A chat bubble that's easier to read than one long string.
- Probably based on a **Models page** that lists models under their
  providers. The bubble would then follow the same layout.
- The owner isn't sure yet what the Models page should look like. Talk it
  through before building anything.


## Questions for that session

- Should the spoken text and the bubble text be different? A list reads
  well on screen but sounds odd spoken aloud.
- Is the Models page a new tab next to Logs and Settings?
- Does the bubble link to the Models page, or show the new models itself?
