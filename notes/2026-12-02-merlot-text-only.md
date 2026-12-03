# 2026-12-02 — merlot: text-only laptop

Set up from strix over ssh, so the owner can take Persona and Claude Code to
the hospital. Branch `no-speech`, made from `mem0-layers`. Not merged, and
not pushed to GitHub: it was sent straight from strix to merlot.


## The machine

- Intel i7 Q720 (2009, no AVX), 7.7 GB RAM, Linux Mint 22.1, 1920x1080.
- No ollama. Every persona in use there runs on Cerebras, so Persona needs
  the internet. So does Claude Code, which is logged in with API billing.


## Using it

- Start: `./persona_start.sh`. Nothing starts by itself at login.
- Closing the chat window shuts Persona down. That is normal.
- Logs: `logs/hub.log` and `logs/llm.log`.


## What was wrong, and what changed

- `uv` was missing, so every service failed with "uv: No such file or
  directory". It is now in `~/.local/bin`.
- `state.json` and `setups/` were copied from strix. The two copies are
  separate from now on, and so is conversation history.
- New: `./persona_install_units.sh --no-speech`. It skips the speech services
  and the LED ring, and makes `~/.config/persona/no-speech`. The hub and
  `persona_start.sh` look for that file. `--speech` undoes it.


## Tested on merlot

- Sal answered a typed line through the hub in about a second.
- "be quiet" works, and there are no "speech output failed" lines.
- The installer was run in a throwaway home folder: text only, again with no
  option, back to speech, and text only again.


## Not done

- Speech on this CPU is not proven either way. Importing faster-whisper's
  engine (ctranslate2) works without AVX, but no transcription has been timed,
  and PocketTTS has not been tried. Don't switch speech on until both have.
- The HEARING label in the chat page still lights up on a text-only machine.
  It means nothing there.
