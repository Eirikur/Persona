# 2026-11-29 — Audio devices: what we learned, and preferred-device lists

Written on tma-1 (Intel desktop, CPU-only) while bringing Persona up from
an rsync of the strix checkout. The findings apply to any machine running
PipeWire; nothing here is specific to tma-1. Nothing in the design section
is built yet.


## How Persona picks audio devices today

- Neither speech service chooses a device. Both use whatever the desktop
  (PipeWire) says is the default.
- Speech input: RealtimeSTT's `AudioToTextRecorder` opens the default
  microphone through PyAudio. No `input_device_index` is passed.
- Speech output: `sd.play()` in `persona_speech_output.py` plays to the
  default output. The 2026-08-26 voice-port note confirms that it follows
  the default when the default is changed.
- So the "right" device is used only if the desktop default happens to be
  right. With several USB audio devices plugged in, it often isn't.


## What went wrong on 2026-11-29, and the fixes

### The default input was a monitor

- The default source was `alsa_output.usb-MONOPRICE_CAVALLI_DAC-00.analog-stereo.monitor`.
  A "monitor" records what a speaker output is playing, not a microphone.
  Speech input would have heard Sal and nothing else.
- Lesson: the desktop default can be a device that's useless to us, so
  "fall back to the default" must also show the user what that default is.

### The ReSpeaker was invisible to PipeWire

- The kernel and ALSA saw the ReSpeaker: `lsusb` showed `2886:001a`, and
  `arecord -l` showed card 1. PipeWire had no device for it, so no app
  could use it.
- Cause: `persona_install.sh` runs a bare `sudo udevadm trigger`. That
  re-announces every device on the machine, not just the ReSpeaker; the
  log shows the keyboard and other input devices being removed and
  re-added at the same moment. WirePlumber (PipeWire's session manager,
  running for two days) lost track of the sound card and never got it back.
- Unplugging and replugging the ReSpeaker did not help. Restarting
  WirePlumber did:

      systemctl --user restart wireplumber

  It interrupts desktop audio for a moment. Afterwards the ReSpeaker
  appeared as a 16 kHz source and WirePlumber made it the default input
  by itself.
- To do: narrow the trigger in `persona_install.sh` to the ReSpeaker only:

      sudo udevadm trigger --subsystem-match=usb --attr-match=idVendor=2886

### Troubleshooting recipe

When a device is plugged in but missing from the sound settings:

1. `lsusb` — does the kernel see it at all?
2. `arecord -l` (inputs) or `aplay -l` (outputs) — does ALSA have a card?
3. `pactl list short sources` / `pactl list short sinks` — does PipeWire?
4. If 1 and 2 say yes and 3 says no: `systemctl --user restart wireplumber`.
5. `pactl get-default-source` — make sure the default isn't a `.monitor`.


## Speech output needs a Hugging Face login

Not a device problem, but it was the last thing keeping Sal silent.

- pocket-tts clones each persona's voice from a sample. Its voice-cloning
  weights (`kyutai/pocket-tts`, about 210 MB) are gated: they download
  only for a logged-in account that has accepted the terms. Without a
  login, every reply fails in speech output with "We could not download
  the weights for the model with voice cloning", and the hub logs a 500
  from `/speak`. The chat text still arrives, so it looks like an audio
  problem when it isn't.
- Signing in on the Hugging Face website is not enough. A token file must
  exist at `$HF_HOME/token`, and the service's `HF_HOME` is `~/AImodels/`.
- `uvx hf auth login` offers "Log in with your browser". It shows a code
  to enter at https://hf.co/oauth/device, then waits. **The token is
  written by that waiting terminal command, not by the website**, so keep
  the terminal open until it prints "Login successful". The first try
  today failed because of this: the browser said "your device has been
  authorized" but no token was ever saved.
- The browser login's token renews itself, which suits a service that
  runs unattended.
- Don't run the login from Claude Code's `!` prompt: it has no real
  terminal for the questions.
- After logging in, restart speech output; it only fetches the weights at
  startup.
- `persona_install_units.sh` now checks for the token file and prints
  these steps when it's missing.


## Design: preferred microphones and outputs (owner, 2026-11-29)

- A **preferred microphone list**, in order. Persona uses the first one
  that's plugged in.
- A **preferred output list**, the same way. Less important than the
  microphone list, but useful with several USB audio devices.
- If no preferred device is available, fall back to the desktop default,
  and **show it in the highlight color** in the chat UI, so it's obvious
  Persona is using a device nobody chose.
- The lists are data, so they belong in `persona_schemas.py` and
  `state.json`, and later in the Settings editor tab.


## Open questions for the build session

- **What to match on.** Device names differ between layers:
  - PipeWire: `alsa_input.usb-Seeed_Studio_reSpeaker_XVF3800_4-Mic_Array_114993701262200415-00.analog-stereo`
    (stable, and includes the serial number, so two identical devices can
    be told apart).
  - PyAudio / sounddevice: a shorter ALSA-style name such as
    `reSpeaker XVF3800 4-Mic Array`, plus an index number that can change
    on every replug. Never store the index.
  - Matching on a plain-text part of the name, like `reSpeaker`, is the
    easiest to read and edit by hand.
- **How to aim at a device without changing the desktop default.**
  Changing the desktop default with `pactl` would also move every other
  app, so that's out. Options to test:
  - Open the device by name in PyAudio/sounddevice. Opening an ALSA
    hardware device directly may bypass PipeWire and take the device
    for ourselves alone. Needs checking.
  - Give each service an environment variable naming the PipeWire node
    (`PULSE_SOURCE` / `PULSE_SINK`, or PipeWire's own target property).
    That would be set in the systemd unit, outside the Python code.
- **When to re-check.** At service start only, or also when a device is
  plugged in or removed while Persona runs?
- **Where the UI shows it.** Probably a small line in the chat window
  naming the input and output in use, highlighted when it's a fallback.


## Side note: the ReSpeaker is also a "keyboard"

The XVF3800 has a HID interface ("Consumer Control"), and X11 adds it as a
keyboard. Probably the mute button. It's harmless, but worth knowing if a
stray key event ever turns up.
