#!/bin/bash

# Persona installer -- one-time system-level setup that a plain `uv run`
# can't handle on its own (udev rules, group membership, etc). Safe to
# re-run: each step checks whether it's already done before changing
# anything.
#
# Usage: ./persona_install.sh [--dependencies]
#
# --dependencies  installs any missing programs Persona needs without
#                 asking, then stops. For unattended installs. Without it,
#                 missing programs are listed and you're asked first.
#
# On a text-only machine (persona_install_units.sh --no-speech) the
# speech-only steps are skipped: the packages for building speech input,
# the ReSpeaker udev rule and the LED ring.


# ─── Settings ────────────────────────────────────────────────────────────────

# Settings go in CONFIG_DIR; data Persona builds up and keeps goes in
# DATA_DIR. These names match persona_schemas.py; change both together.
CONFIG_DIR="$HOME/.config/persona"
DATA_DIR="$HOME/.local/share/persona"

# This file existing is what makes a machine text only. The hub,
# persona_start.sh and persona_install_units.sh look for the same file.
NO_SPEECH_FILE="$CONFIG_DIR/no-speech"

if [ -f "$NO_SPEECH_FILE" ]; then
    SPEECH=0
    echo "Text only: skipping the speech-only steps."
else
    SPEECH=1
fi

DEPENDENCIES_ONLY=0
for option in "$@"; do
    case "$option" in
        --dependencies)  DEPENDENCIES_ONLY=1 ;;
        *)
            echo "Unknown option: $option"
            exit 1
            ;;
    esac
done


# ─── Programs Persona needs ──────────────────────────────────────────────────

# Each line: the command Persona runs, then the apt package that has it.
# uv is not from apt; it gets Astral's own installer further down.
APT_DEPENDENCIES="
chromium     chromium
xdotool      xdotool
wmctrl       wmctrl
notify-send  libnotify-bin
pactl        pulseaudio-utils
curl         curl
fuser        psmisc
"

# uv's installer puts it in ~/.local/bin, which may not be on PATH yet
# in this shell, so look there as well.
UV_FOLDER="$HOME/.local/bin"

MISSING_PACKAGES=""

# Read from a here-string, not a pipe: a piped "while" runs in a subshell,
# and MISSING_PACKAGES would come back empty.
while read -r command package; do
    if [ -z "$command" ]; then
        continue
    fi
    if ! command -v "$command" > /dev/null; then
        echo "Missing: $command  (apt package $package)"
        MISSING_PACKAGES="$MISSING_PACKAGES $package"
    fi
done <<< "$APT_DEPENDENCIES"

MISSING_UV=0
if ! command -v uv > /dev/null && [ ! -x "$UV_FOLDER/uv" ]; then
    echo "Missing: uv  (from Astral's installer, into $UV_FOLDER)"
    MISSING_UV=1
fi

# Packages with no command to look for, checked by package name. Speech
# input's PyAudio has no ready-made wheel on Linux, so uv compiles it,
# which needs a compiler, Python's headers and PortAudio's headers.
BUILD_PACKAGES="build-essential python3-dev portaudio19-dev"

if [ "$SPEECH" -eq 1 ]; then
    for package in $BUILD_PACKAGES; do
        if ! dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q "ok installed"; then
            echo "Missing: $package  (needed to build speech input's PyAudio)"
            MISSING_PACKAGES="$MISSING_PACKAGES $package"
        fi
    done
fi

if [ -z "$MISSING_PACKAGES" ] && [ "$MISSING_UV" -eq 0 ]; then
    echo "All the programs Persona needs are installed."
    INSTALL_NOW=0
elif [ "$DEPENDENCIES_ONLY" -eq 1 ]; then
    INSTALL_NOW=1
elif [ -t 0 ]; then
    read -r -p "Install the missing programs now? [y/N] " answer
    if [ "$answer" = "y" ] || [ "$answer" = "Y" ]; then
        INSTALL_NOW=1
    else
        INSTALL_NOW=0
        echo "Not installing them. Persona won't start properly without them."
    fi
else
    # No one to ask (no terminal) and no --dependencies: only warn.
    INSTALL_NOW=0
    echo "Not installing them: run again in a terminal, or with --dependencies."
fi

if [ "$INSTALL_NOW" -eq 1 ] && [ -n "$MISSING_PACKAGES" ]; then
    if command -v apt-get > /dev/null; then
        echo "Installing$MISSING_PACKAGES (needs sudo)..."

        # Unattended, there may be no terminal: tell apt not to ask
        # package questions, which would only print warnings anyway.
        if [ "$DEPENDENCIES_ONLY" -eq 1 ]; then
            sudo DEBIAN_FRONTEND=noninteractive apt-get install -y $MISSING_PACKAGES
        else
            sudo apt-get install -y $MISSING_PACKAGES
        fi
    else
        echo "No apt-get here. Install these with your package manager:$MISSING_PACKAGES"
    fi
fi

# curl may only just have been installed above, so uv comes second.
if [ "$INSTALL_NOW" -eq 1 ] && [ "$MISSING_UV" -eq 1 ]; then
    echo "Installing uv into $UV_FOLDER..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
fi

if [ "$DEPENDENCIES_ONLY" -eq 1 ]; then
    echo "Done (dependencies only)."
    exit 0
fi


# ─── Persona's folders ────────────────────────────────────────────────────────

# CONFIG_DIR and DATA_DIR (see Settings above) and the drop folders are
# made here, before the first run, so they can be looked at beforehand.

PERSONA_FOLDERS="
$CONFIG_DIR
$DATA_DIR
$DATA_DIR/dropped/voices
$DATA_DIR/dropped/fonts
"

for folder in $PERSONA_FOLDERS; do
    if [ -d "$folder" ]; then
        echo "Folder already there: $folder"
    else
        mkdir -p "$folder"
        echo "Made folder: $folder"
    fi
done


# ─── Text only: nothing more to do ───────────────────────────────────────────

# Everything below is for the ReSpeaker microphone and its LED ring.

if [ "$SPEECH" -eq 0 ]; then
    echo "Text only: no ReSpeaker udev rule or LED ring."
    echo "Done."
    exit 0
fi


# ─── ReSpeaker LED ring: USB access without sudo ─────────────────────────────

RESPEAKER_RULE_FILE="/etc/udev/rules.d/99-persona-respeaker.rules"
RESPEAKER_RULE_LINE='SUBSYSTEM=="usb", ATTR{idVendor}=="2886", ATTR{idProduct}=="001a", MODE="0660", GROUP="plugdev"'

if [ -f "$RESPEAKER_RULE_FILE" ] && grep -qF "$RESPEAKER_RULE_LINE" "$RESPEAKER_RULE_FILE"; then
    echo "ReSpeaker udev rule already installed."
else
    echo "Installing ReSpeaker udev rule (needs sudo)..."
    echo "$RESPEAKER_RULE_LINE" | sudo tee "$RESPEAKER_RULE_FILE" > /dev/null
    sudo udevadm control --reload-rules

    # Re-announce only the ReSpeaker. A bare "udevadm trigger" re-announces
    # every device on the machine, which left WirePlumber unable to see
    # the ReSpeaker's sound card (notes/2026-11-29-audio-devices.md).
    sudo udevadm trigger --subsystem-match=usb --attr-match=idVendor=2886
    echo "Installed. Unplug and replug the ReSpeaker for the new permissions to take effect."
fi

if ! groups "$USER" | grep -qw plugdev; then
    echo "Warning: $USER is not in the 'plugdev' group -- the udev rule above won't grant access."
    echo "Run: sudo usermod -aG plugdev $USER   (then log out and back in)"
fi

# ─── ReSpeaker LED ring: systemd unit ─────────────────────────────────────────

DIR="$(cd "$(dirname "$0")" && pwd)"
LED_RING_UNIT="$HOME/.config/systemd/user/persona-led-ring.service"
LED_RING_UNIT_WANT="persona-led-ring.service"

chmod +x "$DIR/persona_led_ring.py"

NEEDS_RELOAD=0

DESIRED_UNIT="[Unit]
Description=Persona LED Ring Service
After=persona-hub.service network.target
PartOf=persona.target

[Service]
SuccessExitStatus=143
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$DIR/persona_led_ring.py
WorkingDirectory=$DIR
Restart=always
StandardOutput=append:$DIR/logs/led-ring.log
StandardError=append:$DIR/logs/led-ring.log

[Install]
WantedBy=default.target"

if [ "$(cat "$LED_RING_UNIT" 2>/dev/null)" = "$DESIRED_UNIT" ]; then
    echo "LED ring systemd unit already installed."
else
    echo "Installing LED ring systemd unit..."
    mkdir -p "$(dirname "$LED_RING_UNIT")"
    echo "$DESIRED_UNIT" > "$LED_RING_UNIT"
    NEEDS_RELOAD=1
fi

PERSONA_TARGET="$HOME/.config/systemd/user/persona.target"
if [ -f "$PERSONA_TARGET" ] && ! grep -q "$LED_RING_UNIT_WANT" "$PERSONA_TARGET"; then
    echo "Adding LED ring to persona.target..."
    sed -i "s/^Wants=.*/& $LED_RING_UNIT_WANT/" "$PERSONA_TARGET"
    NEEDS_RELOAD=1
fi

# Lemonade (AMD's local model server) installs its own user service,
# lemond.service. If it is on this machine, starting Persona starts it too,
# for personas on the "lemonade" provider. Wants= only asks: Persona still
# runs if Lemonade fails.
LEMONADE_UNIT_WANT="lemond.service"
if [ -f "$PERSONA_TARGET" ] && systemctl --user cat "$LEMONADE_UNIT_WANT" >/dev/null 2>&1 \
       && ! grep -q "$LEMONADE_UNIT_WANT" "$PERSONA_TARGET"; then
    echo "Adding Lemonade to persona.target..."
    sed -i "s/^Wants=.*/& $LEMONADE_UNIT_WANT/" "$PERSONA_TARGET"
    NEEDS_RELOAD=1
fi

if [ "$NEEDS_RELOAD" -eq 1 ]; then
    systemctl --user daemon-reload
fi

echo "Done."
