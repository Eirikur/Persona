# 2027-01-01 — Startup latency, and Unsloth after a reboot

Measured by stopping and starting Persona five times with a timing script
(persona_shutdown.sh, then persona_start.sh; seconds from the start script).
Sal in the room, on Lemonade Gemma-4-26B-A4B. Nothing changed in the code.


## ─── The cause: the startup warmup ───────────────────────────────────────

`startup_event` in persona_hub.py sends Sal's model the word "warmup" and
WAITS for the whole reply (up to 60 s) before the hub opens port 8400. The
chat window can't load until then. Gemma answers "warmup" at length:

| Run              | Warmup reply            | Hub ready | Window | Provider checks done |
|------------------|-------------------------|-----------|--------|----------------------|
| 1 (Gemma loaded) | 4,133 tokens, 91 s      | 62 s (gave up at 60) | 63 s | 66 s |
| 2 (Gemma loaded) | 1,119 tokens, 24 s      | 26 s      | 28 s   | 32 s                 |
| 3 (Gemma loaded) | 1,164 tokens, 26 s      | 28 s      | 29 s   | 32 s                 |
| 4 (unloaded first) | load ~4 s + 887 tokens, 12 s | 18 s | 20 s | 22 s                 |

- Everything else takes ~2 s before the warmup and ~3-4 s after it.
- Speech-in is listening at ~5.6 s.
- Model-list downloads are NOT the cause: check_providers runs in a
  background thread and finishes 3-4 s after the hub is up.
- Worse than the wait: Lemonade runs Gemma with `--parallel 1`, and the
  reply keeps generating after the hub gives up (run 1: until 91 s). The
  owner's first question queues behind it.
- persona_llm.py passes no max_tokens, so the warmup can't be capped from
  the hub alone.
- Not a true reboot: the disk cache was warm. After a reboot, reading
  Gemma's 17 GB adds seconds to the model load. That load runs in the
  background already (load_local_model), so it needn't hold the window.

Fix BUILT (owner approved, 2027-01-01): the warmup block is deleted, with
a comment in its place. load_local_model already loads the Lemonade model
in the background, and cloud providers need no warming. The owner's point:
any newly chosen model could answer "warmup" at length, so a reply doesn't
belong in startup.

Measured after the fix, full stop + start with Lemonade unloaded first:

| Step                     | Before (run 4) | After  |
|--------------------------|----------------|--------|
| Hub answers              | 18.3 s         | 1.8 s  |
| Chat window open         | 19.6 s         | 3.0 s  |
| Speech-in listening      | 5.6 s          | 5.3 s  |
| Provider checks done     | 21.8 s         | 7.6 s  |
| Gemma loaded (background)| -              | 5 s, no reply generated |

Hub-only restart: answers in 3.6 s (most of it the old hub's shutdown).
Still to see in practice: how long Sal's first real reply takes.


## ─── Unsloth Studio after a reboot ──────────────────────────────────────

- No unit or autostart: Studio is a desktop app (launcher
  ~/.local/share/applications/unsloth-studio.desktop) or the owner's `us`
  alias (~/scripts/unsloth.sh: `unsloth studio`, then Firefox at 8888).
- Tried once headless: `HF_HOME=/home/eh/AImodels HF_HUB_CACHE=/home/eh/AImodels
  unsloth studio -q`. Healthy on 8888 in ~2 s, the UNSLOTH_API_KEY in .env
  works, 19 models listed (incl. House's unsloth/GLM-5.3-Flash-GGUF), and no
  model loaded by itself. Then stopped.
- Only House uses Unsloth, and House wasn't in the room, so Unsloth being
  down cost nothing at startup. It just leaves House unable to answer.
- Possible later: a persona-unsloth.service user unit (with the two HF
  variables set on the unit, since units skip ~/.bashrc), started by
  persona_start.sh like lemond. Open questions: does the desktop app then
  attach to it or take 8889, and should a model load (memory competes with
  Lemonade)?
