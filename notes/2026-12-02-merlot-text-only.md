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

- Speech is installed but switched off. Both speech environments are built
  (PyAudio needed `python3-dev` and `portaudio19-dev` from apt) and the models
  are copied. Every library runs without AVX. Nothing has been tried with a
  real microphone or speaker, or through the speech services.
- Speech is slow here. Whisper on a 1.8 s clip, int8, 4 threads: tiny 2.1 s,
  base.en 3.8 s, small.en 12.6 s. All three got every word right, but it is
  one short clip. PocketTTS renders at about real time (4.8 s for 4.8 s of
  speech), so expect a wait before Sal speaks and maybe gaps between chunks.
- Before `--speech` is any use here, `STT_MODEL` in `persona_speech_input.py`
  must be base.en or tiny on this machine only. It is a constant shared with
  strix (medium.en), so it needs a per-machine setting first.
- The battery reports about 3% of its design capacity. Keep it plugged in.
- The HEARING label in the chat page still lights up on a text-only machine.
  It means nothing there.
