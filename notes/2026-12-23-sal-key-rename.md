# Sal's key: "default" → "sal" (2026-12-23)

## Why

Sal's internal key in state.json was "default", so every place that shows a
name needed a special case ("default" means Sal). The coming Personas tab
would have needed one more. With the key "sal", the ordinary rule works:
the key with a capital letter is the display name.

## What was already "sal" (nothing to move)

- mem0 memories: `mem0_agent_id()` uses the display name in lower case.
- Prompt files: `personas/sal/`, same rule.
- alerts.json and timers.json store the display name "Sal".

## What changes

1. `persona_schemas.py`
   - Built-in personas, `active_persona` and `loaded_personas` defaults:
     "default" → "sal".
   - `load()` migrates an old state.json once: the "default" persona becomes
     "sal" (key and `name` field), in `active_persona` and `loaded_personas`
     too. The old file is first copied to `state.json.bak-sal-key`.
   - Not changed: the voice and input profiles named "default". Those are
     the shared voice and input, not Sal.
2. `persona_hub.py`: `display_name()` loses its special case.
3. `persona_chat.html`: `personaDisplayName()` loses its special case;
   `personaBubbleName()` keeps "Salice", now keyed on "sal".
4. `persona_sal.sh`: loads `/persona/sal/load`.
5. `tests/test_self_hear.py`: the display-name test.

Left alone: `tests/latency_results/*.json` (history).

## Older branches after the migration

state.json is shared by every branch. A branch without this change, reading
the migrated file, still runs: its `display_name("sal")` is "Sal" by the
ordinary rule. Its chat page still shows "Sal" in the roster (CSS
capitalizes), but bubbles say "Sal" instead of "Salice", and its
persona_sal.sh fails on /persona/default/load. Cosmetic, no crash.

Checked 2026-12-23: only the hub (and modules it imports) loads or saves
state.json, so no other service needed a restart. tool_log.db and research
files store display names ("Sal"), so old records read the same.

## Git plan

1. Branch `sal-key` from `main`, in a scratch worktree (the live checkout
   stays on `personas-tab`, which the running hub uses).
2. Make the change there, run `tests/test_self_hear.py`, commit.
3. Merge `sal-key` into `local-models`, then `local-models` into
   `personas-tab`.
4. Restart only the hub (on `personas-tab`) and check: the migration ran
   once, the backup exists, the roster shows Sal, Sal answers.
5. Remove the scratch worktree.
6. Main: fast-forward to `sal-key` once the owner agrees. No push unless asked.
