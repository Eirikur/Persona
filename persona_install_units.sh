#!/bin/bash

# Persona core-unit installer -- gets a fresh checkout (git clone or rsync)
# to the point where ./persona_start.sh works. Safe to re-run: each step
# checks whether it's already done before changing anything.
#
# Meant to be merged into persona_install.sh later. Until then, run this
# one instead; it calls persona_install.sh itself.
#
# Usage: ./persona_install_units.sh [--no-start]
#
# --no-start installs everything but doesn't start the services.


# ─── Settings ────────────────────────────────────────────────────────────────

DIR="$(cd "$(dirname "$0")" && pwd)"
UNIT_SOURCE_DIR="$DIR/systemd/user"
UNIT_INSTALL_DIR="$HOME/.config/systemd/user"

# The unit files in the repo were written on strix with this path baked in.
# It is replaced by wherever this checkout actually lives.
REPO_PATH_IN_UNITS="/home/eh/Proj/Persona"

NO_START=0
if [ "$1" = "--no-start" ]; then
    NO_START=1
fi


# ─── Prerequisites: warn about missing commands ──────────────────────────────

# Nothing here installs packages -- it only tells you what's missing.
# uv builds each service's Python environment on first run.

for command in uv ollama curl xdotool chromium fuser; do
    if ! command -v "$command" > /dev/null; then
        echo "Warning: '$command' is not installed -- Persona needs it."
    fi
done


# ─── Log directory ───────────────────────────────────────────────────────────

# logs/ is gitignored, so a fresh clone doesn't have it. The units write
# with systemd's append:, which won't create a missing directory, so the
# services would fail to start without it.

if [ -d "$DIR/logs" ]; then
    echo "logs/ directory already exists."
else
    echo "Creating logs/ directory..."
    mkdir -p "$DIR/logs"
fi


# ─── Core systemd units ──────────────────────────────────────────────────────

# Each unit is installed with the repo path replaced by this checkout's
# path, and only rewritten when the installed copy differs.
#
# persona.target is the exception: it is installed only when missing,
# because persona_install.sh adds the LED ring to its Wants= line
# afterwards. Overwriting it on every run would undo that each time.

mkdir -p "$UNIT_INSTALL_DIR"

NEEDS_RELOAD=0

for source_file in "$UNIT_SOURCE_DIR"/*.service "$UNIT_SOURCE_DIR"/*.target; do
    unit_name="$(basename "$source_file")"
    installed_file="$UNIT_INSTALL_DIR/$unit_name"

    desired_unit="$(sed "s|$REPO_PATH_IN_UNITS|$DIR|g" "$source_file")"

    if [ "$unit_name" = "persona.target" ] && [ -f "$installed_file" ]; then
        echo "$unit_name already installed."
    elif [ "$(cat "$installed_file" 2>/dev/null)" = "$desired_unit" ]; then
        echo "$unit_name already installed."
    else
        echo "Installing $unit_name..."
        echo "$desired_unit" > "$installed_file"
        NEEDS_RELOAD=1
    fi
done

if [ "$NEEDS_RELOAD" -eq 1 ]; then
    systemctl --user daemon-reload
fi


# ─── Hugging Face login: Sal's cloned voice ──────────────────────────────────

# Speech output (pocket-tts) clones each persona's voice from an audio
# sample. The voice-cloning weights are gated on Hugging Face: they only
# download for a logged-in account that has accepted the model's terms.
# Without a login, speech output fails on every reply with "We could not
# download the weights for the model with voice cloning".
#
# The login needs the user's own account, so this only checks and explains.
# HF_TOKEN_DIR must match HF_HOME in systemd/user/persona-speech-out.service.

HF_TOKEN_DIR="$HOME/AImodels"

if [ -f "$HF_TOKEN_DIR/token" ]; then
    echo "Hugging Face login found."
else
    echo
    echo "Warning: not logged in to Hugging Face on this machine."
    echo "Speech output can't use the personas' cloned voices until you are."
    echo "Signing in on the website is not enough -- a token file is needed:"
    echo "  1. Accept the terms at https://huggingface.co/kyutai/pocket-tts"
    echo "  2. In an ordinary terminal window, run:"
    echo "       HF_HOME=$HF_TOKEN_DIR uvx hf auth login"
    echo "     and choose \"Log in with your browser\", or choose \"Paste an"
    echo "     access token\" and paste a Read token made at"
    echo "     https://huggingface.co/settings/tokens"
    echo "  3. Check it worked:  HF_HOME=$HF_TOKEN_DIR uvx hf auth whoami"
    echo "  4. Then: systemctl --user restart persona-speech-out.service"
    echo
fi


# ─── System setup: udev rule, LED ring ───────────────────────────────────────

# persona_install.sh asks for sudo the first time, for the udev rule.

"$DIR/persona_install.sh"


# ─── First start: text only ──────────────────────────────────────────────────

# Start without the speech services, so a problem in the hub or LLM
# shows up on its own before speech is added.

if [ "$NO_START" -eq 1 ]; then
    echo "Skipping start (--no-start)."
    exit 0
fi

echo
echo "Starting Persona without voice..."
"$DIR/persona_start.sh" --no-voice

echo
systemctl --user --no-pager list-units 'persona-*'

echo
echo "The first start is slow: uv is building each service's environment."
echo "Watch it with:  tail -f $DIR/logs/hub.log $DIR/logs/llm.log"
echo "When that looks healthy, run ./persona_start.sh for the full stack."
