#!/usr/bin/env bash
# Start Persona if it isn't running; do nothing if it is.
#
# Run by persona-wake.timer, which the hub points at 2 minutes before its
# soonest timer (see persona_wake.py), so a reminder isn't missed just
# because Persona was stopped. Safe to run by hand at any time.
#
# persona_start.sh restarts every service, which would cut off a persona in
# mid-sentence, so it only runs when the hub is down.

DIR="$(cd "$(dirname "$0")" && pwd)"

if systemctl --user is-active --quiet persona-hub.service; then
    echo "persona_wake: Persona is already running."
    exit 0
fi

echo "persona_wake: Persona isn't running; starting it for a timer."
exec "$DIR/persona_start.sh"
