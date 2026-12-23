# 2026-12-22 — Local model servers: Lemonade, Unsloth, and sharing memory

Branch: `local-models`.

## Where things are

- **Lemonade** (AMD, `lemond.service`, 127.0.0.1:13305, OpenAI API at
  `/api/v1`) is Persona's `lemonade` provider. Hal runs gpt-oss-120b on it.
  Downloaded: gpt-oss-120b-mxfp-GGUF (63 GB), Gemma-4-26B-A4B-it-GGUF
  (18 GB), Qwen4-35B-A3B-GGUF (37 GB, Unsloth's UD-Q4_K_XL).
- Already built today: the reminder fallback (a timer whose persona can't
  answer becomes a "⏰ Reminder" alert), Persona starting Lemonade, and the
  model loaded at hub startup.
- **Unsloth Studio** 2026.12.8 is installed (`~/.unsloth/studio`, CLI
  `unsloth`, default port 8888, API needs a key). Not running, except a
  leftover NPU helper (`flm_host.py`, port 33047) that uses Lemonade's own
  FLM engine.

## Owner's view (2026-12-22)

- Prefers Unsloth Studio's UI right now; Lemonade's UI is unusable.
- Fine-tuning with Unsloth later is interesting, not needed now.
- Knows the two servers compete for memory: Persona should warn, or even
  refuse.
- Thinking of a future model server on a different machine.
- Wants an alert like: "A persona needs the Unsloth provider. Major is
  using Lemonade. Shall I remove Major from the chat, shut down Lemonade,
  and load the new persona using Unsloth?"

## Design

- **What conflicts is memory, not providers.** A table of the model
  servers that share this machine's memory, `LOCAL_MODEL_SERVERS`, each
  with its address and how to free it. A server on another machine isn't
  in it and never conflicts: moving to a remote box is one row removed.
- **When to check:** when a persona would need a local server (loaded into
  the room; at hub startup, with the startup model load), and another
  local server is in use by a persona in the room.
- **Free, don't stop:** Lemonade can unload its model (`POST /unload`),
  which frees the memory but keeps the service. Preferred over stopping it.
  Unsloth's equivalent: to find out from its API.
- **Action alerts (later):** today a popup button goes to the persona as a
  new turn. Switch / Keep buttons must run hub code instead: a new kind of
  alert. Would also suit "use the new model? [Okay]" from the provider check.

## Build order

1. Start Unsloth Studio; find its OpenAI-style endpoint; no-persona test.
2. `unsloth` provider (one table row; key in `.env`).
3. The conflict check: a plain warning, logged and spoken.
4. The action alert with Switch / Keep buttons.

**Approved by the owner 2026-12-22: steps 1–3.** Step 4 waits: live with
the warning first and see how often the conflict happens.
