#!/bin/bash

# Ensure DISPLAY is set
export DISPLAY=:0

# Wait for Hub to be ready
until curl -sf http://127.0.0.1:8400/openapi.json >/dev/null 2>&1; do
    sleep 0.5
done

# Cleanup existing windows/processes
# Only Persona's own page titles, matched whole: a looser match such as
# 'Persona' also closes any terminal whose title mentions the project
# (Claude Code names its terminal after the session, e.g. "Persona timer
# design"), which killed Claude Code twice on 2026-12-19.
# The chat window's title follows its tab (Chat, Trace, ...), so each is listed.
PERSONA_WINDOWS='^Persona (Chat|Trace|Logs|Settings|Personas|Test|Backstage|Data|Memory|Models)$'
timeout 2 xdotool search --name "$PERSONA_WINDOWS" windowclose 2>/dev/null || true
pkill -TERM -f 'persona_chat' 2>/dev/null
sleep 0.5
pkill -KILL -f 'persona_chat' 2>/dev/null
sleep 0.3

# Launch Chromium
# We use exec so that chromium becomes PID 1 of the service
# Height includes room for the tab bar and roster row added under the header.
#
# The chat window gets its own browser profile. Without one, Chromium hands
# the window to the everyday browser that is already running (the service
# then exits at once) and restores that browser's remembered window size,
# ignoring --window-size.
exec chromium --app="http://localhost:8400/ui/persona_chat.html?v=$(date +%s)" \
    --user-data-dir="$HOME/.config/persona/chromium" \
    --no-restore-last-session \
    --window-size=1200,1600
