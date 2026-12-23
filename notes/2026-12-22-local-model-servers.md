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

## Step 1 results (2026-12-22, evening)

- **API key:** `unsloth studio run` prints one ("API Key: sk-u…"); the
  desktop app never shows it (it logs in with the password). Captured
  into `.env` as `UNSLOTH_API_KEY` without passing through the chat. The
  same key works on every Studio server (8888 desktop, 8889 `run`).
- **Two Studio servers:** the desktop Studio holds 8888; `studio run`
  then starts a second one on 8889. Persona's `unsloth` provider points
  at 8888 (the desktop one, model loaded from its UI).
- **One model store, two layouts:** Lemonade keeps models straight in
  `~/AImodels/models--…`; Studio with `HF_HOME=~/AImodels` looks in
  `~/AImodels/hub/models--…`, missed Lemonade's copy and started a 36 GB
  download. `HF_HUB_CACHE=/home/eh/AImodels` points it at Lemonade's
  folder. Studio's model list then shows Lemonade's downloads too.
  (A systemd unit also lacks `HF_HOME` from ~/.bashrc: set it on the unit.)
- **Qwen4-35B-A3B UD-Q4_K_XL on Studio:** warm first token 0.18 s,
  ~62 tok/s (90 tok/s on the tool call); correct `set_timer` (20:00,
  repeat 1440). Stretches the two-sentence rule; once wrote its own plan
  ("use a popup with a button") into the timer note.
- **Memory warning, confirmed:** Studio loaded Qwen with its full
  1,048,576-token context, and the machine went to 90 GB used (34 GB
  free) for a 37 GB model, the KV cache taking the rest. For Persona a
  32k context is plenty: pass `-c 32768` (studio run passes llama-server
  flags through), or set the context in Studio's load settings. This is
  the conflict the step 3 warning is for.
- Test server stopped afterwards; memory back to 111 GB free.
- **Ornith-1.5-122B UD-Q4_K_XL on desktop Studio (8888):** 75 GB weights.
  Reloaded via `POST /v1/load` with `max_seq_length: 32768` (the UI
  slider doesn't reload by itself; `/v1/unload` wants `model_path`):
  free memory 29 → 36 GB. Warm first token 0.46 s, ~30 tok/s; tersest
  replies of the three. Pills timer: set tomorrow 20:00 because the test
  ran after 8 pm (the test uses the real clock; Qwen and gpt-oss ran
  before 8 pm, so "today" was right for them). Tool turn 15 s (400
  tokens of reasoning). Ornith and gpt-oss
  can never be loaded together.

## Speed comparison on Lemonade (2026-12-22, 8:25 pm)

| Model                  | Load+1st | Warm 1st tok | tok/s | Notes                        |
|------------------------|----------|--------------|-------|------------------------------|
| Qwen4-35B-A3B          | 17 s     | 0.19 s       | ~72   | fastest replies (1-3 s); writes stage directions into timer notes |
| gpt-oss-120b (earlier) | 34 s     | 0.26 s       | ~55   | Hal's model, kept the rule   |
| Gemma-4-26B-A4B        | 7 s      | 0.22 s       | ~51   | reasons 300-480 tokens before every reply: 6-8 s per answer |
| Ornith-1.5-122B Studio | -        | 0.46 s       | ~30   | tersest                      |

All four made a correct daily pills timer. Felt speed is set by reasoning
length more than tok/s. Lemonade holds one model at a time and swaps on
request (Hal's next reply reloads gpt-oss).

## Hal on Qwen 4 (2026-12-22, evening)

Hal's model set to `Qwen4-35B-A3B-GGUF` (provider still lemonade; state.json
edited with the hub stopped). Owner is trying him in conversation. To go
back: clear Hal's model (Lemonade default is gpt-oss).

**Wish, not designed:** a UI for choosing providers and models. The owner
notes the OpenRouter and Lemonade lists are long; design it another night.
