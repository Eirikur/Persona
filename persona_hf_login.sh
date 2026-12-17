#!/bin/bash

# Hugging Face login for speech output's cloned voices.
#
# Speech output (pocket-tts) clones each persona's voice from an audio
# sample. The voice-cloning weights are gated on Hugging Face: they only
# download for a logged-in account that has accepted the model's terms.
# Without a login, every reply in a cloned voice fails with "We could not
# download the weights for the model with voice cloning".
#
# This logs in, checks the login worked, and restarts speech output so it
# picks the token up. Safe to re-run: an existing login is kept unless
# you ask to replace it.
#
# Usage: ./persona_hf_login.sh
#
# Needs a terminal: the login asks you for a token or a browser sign-in.


# ─── Settings ────────────────────────────────────────────────────────────────

# Must match HF_HOME in systemd/user/persona-speech-out.service. The token
# is saved here as "token", not in the usual ~/.cache/huggingface.
HF_TOKEN_DIR="$HOME/AImodels"

MODEL_PAGE="https://huggingface.co/kyutai/pocket-tts"
TOKENS_PAGE="https://huggingface.co/settings/tokens"

SPEECH_OUT_UNIT="persona-speech-out.service"

# uv's installer puts it in ~/.local/bin, which may not be on PATH yet.
export PATH="$HOME/.local/bin:$PATH"


# ─── Is there a terminal to ask in? ──────────────────────────────────────────

if [ ! -t 0 ]; then
    echo "The Hugging Face login needs a terminal. Run this in a terminal window:"
    echo "  $0"
    exit 1
fi


# ─── Already logged in? ──────────────────────────────────────────────────────

mkdir -p "$HF_TOKEN_DIR"

if [ -f "$HF_TOKEN_DIR/token" ]; then
    echo "Already logged in to Hugging Face as:"
    HF_HOME="$HF_TOKEN_DIR" uvx hf auth whoami
    echo
    read -r -p "Log in again anyway? [y/N] " answer
    if [ "$answer" != "y" ] && [ "$answer" != "Y" ]; then
        echo "Keeping the current login."
        exit 0
    fi
fi


# ─── Log in ──────────────────────────────────────────────────────────────────

echo
echo "Before logging in, accept the model's terms (once per account):"
echo "  $MODEL_PAGE"
echo
echo "Then log in below. Choose \"Log in with your browser\", or choose"
echo "\"Paste an access token\" and paste a Read token made at"
echo "  $TOKENS_PAGE"
echo

HF_HOME="$HF_TOKEN_DIR" uvx hf auth login


# ─── Check it worked ─────────────────────────────────────────────────────────

echo
if HF_HOME="$HF_TOKEN_DIR" uvx hf auth whoami; then
    echo "Logged in. Token saved in $HF_TOKEN_DIR/token"
else
    echo "The login didn't work. Nothing restarted; run this again to retry."
    exit 1
fi


# ─── Restart speech output ───────────────────────────────────────────────────

# Speech output reads the token when it loads the model, so it only sees
# a new login after a restart. Only restart it if it's already running.

if systemctl --user is-active --quiet "$SPEECH_OUT_UNIT"; then
    echo "Restarting speech output so it uses the new login..."
    systemctl --user restart "$SPEECH_OUT_UNIT"
    echo "Done. The first cloned-voice reply downloads the weights, so it is slow."
else
    echo "Speech output isn't running; it will use the login when it starts."
fi
