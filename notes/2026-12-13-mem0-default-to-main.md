# mem0 on by default — commit to main (2026-12-13)

## Change

`persona_hub.py`: `MEM0_ON = True` (was False). The Settings box follows
the hub's /state, so it starts ticked. MEM0_API_KEY is present in .env.

## Git plan

The hub runs from the time-awareness checkout (10 commits ahead of main),
so main is not checked out in place.

1. Commit only `persona_hub.py` on time-awareness.
   (`persona_schemas.py` has an unrelated trailing-space change: left alone.)
2. `git worktree add <scratchpad>/main-wt main`
3. In that worktree: `git cherry-pick <commit>` — main gets the same change.
4. `git worktree remove <scratchpad>/main-wt`
5. No push unless asked.

## Same session, next steps

- Startup provider check tests each key with an authorized call.
- Research tool says plainly when it found nothing.
- Then: Sal (the `default` persona) back to Cerebras; test port 8401 directly.
- Cause of the 2026-12-13 silent failure: OpenRouter key rejected
  (401 "User not found"); the model-list check passed because OpenRouter's
  /models needs no key.

## Outcome

- mem0 default: main 412edf6, time-awareness 4916853. Not pushed.
- Key check (time-awareness 8733c7e): OpenRouter now shows key_rejected.
  The OpenAI key is also rejected (no persona uses it).
  Not checked at startup yet: PPLX_API_KEY (research), MEM0_API_KEY.
- Research tool note when nothing is found (time-awareness aa86081).
- Sal (`default`) back to cerebras / gpt-oss-120b via POST /provider/cerebras;
  direct 8401 chat test answered.
- Needs restarts to take effect: persona-llm, then the hub.
- Still open: a failed reply is silent (500, nothing on screen, not replayed).
