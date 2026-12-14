# Implement today (2026-12-13)

Owner's list. Nothing here is built yet unless marked DONE.

## Already done this session (time-awareness and main, not pushed)

- DONE mem0 on by default.
- DONE startup key checks: OpenRouter key via GET /api/v1/key; Perplexity
  (GET /v1/models) and mem0 (GET /v1/ping/).
- DONE research tool tells the persona when it found nothing / failed.
- DONE Sal back on cerebras / gpt-oss-120b.
- PENDING restarts (persona-llm, then hub) so all of the above is live.

## 1. Model failure is never silent

See notes/2026-12-13-silent-failure-proposal.md. Decided: System speaks a
short reworded line; raw provider text to Trace and the bubble.
Owner still thinking about the rest.
Idea raised: a fallback model, so Sal herself reports her model failing.

## 2. A crashing tool is reported by Sal

Today `run_tool_call()` (persona_llm.py) doesn't catch an exception from
`tool["run"](args)`, so a crash becomes the same silent 500. Catch it and
return "The <tool> tool failed: <reason>. Tell the owner ..." as the tool
result. The model still works, so Sal reads it and reports it herself.

## 3. Tool results go into Sal's history

Problem: `remember_exchange` keeps only the question and Sal's final
words, so "more detail on point 3, Sal" has nothing to work from.

Sizes from the tool log (106 research calls, chars; ~4 chars per token):
quick median 1,900 / max 3,300; normal 4,200 / 10,200;
deep 10,400 / 18,500. Replay holds 10 exchanges, so keeping every result
in full could add tens of thousands of tokens to every call.

Owner's idea: on success, save the full result to a file; tell Sal it
succeeded plus the file name.

Needs: a `read_research(file)` tool, since Sal can't open files herself.

Why files (owner, 2026-12-13): saved tool results are the start of a
future encyclopedia-like resource built from them. So files are kept,
not temporary, and each should say what was asked, when, by whom, and
from which source -- enough to index later.

Proposed mix (to agree on):
- Latest research result kept in full (follow-ups are usually right away).
- Older results shrink to one line: question, ok/failed, file name.
- Delivered as a "Your recent research" block in the system prompt
  (like the overheard block), not as replayed tool messages (those need
  matching call ids, and providers are strict about them).

Open questions:
- Where the files live (temporary? ~/.local/share/persona/research/?) and
  when they are deleted. "Temporary" vs. being able to discuss it tomorrow.
- Only research, or news_read results too?
- How many full results to keep (1? 2?).

## Owner's answers (2026-12-13) and what was built

Answers: restart yes; order B, A, C; no pop-up; failure note into Sal's
history; research only; newest result only in full;
~/.local/share/persona/research/ (move things out of the repo, it won't
always be writable); push at end of today, after the owner has tested.

- DONE restarts: everything above is live.
- DONE B (5a18d65; main e4a91d9): a crashing tool, or arguments that
  aren't JSON, becomes a tool result Sal reads and reports.
- DONE A (ccf568c, time-awareness only -- reply_as() isn't on main yet):
  LLM service answers 502 {provider, kind, text}; hub's reply_failed():
  red Trace line, System speaks "Sal couldn't answer: the OpenRouter key
  was refused." with "Details: ..." in the bubble, window raised + notify,
  failure note in Sal's history.
- DONE C (b3d85fd, time-awareness only): research files, read_research
  tool (offered automatically with research), research block in prompt.
  Tested offline in a scratch folder; not yet with a real Perplexity call.

## Owner's tests after the nap

1. C: "Sal, research <something small>." Then check
   ~/.local/share/persona/research/ has a new file. Ask a follow-up
   ("more detail on point 2"): she should answer from it without
   researching again. Ask a second research question, then ask about the
   first one: she should call read_research (Data window shows it).
2. A: in the Settings/provider control, switch Sal to OpenRouter (dead
   key), say something to her. Expect System's short spoken line, the
   Details bubble, a red Trace line. Switch back to Cerebras, ask "Sal,
   what happened?" -- she should know.
   Listen: does Sal read a research file name aloud? (The tool result
   ends "(Saved as research file ...md.)" and the prompt lists names.)
3. Then: push main and time-awareness. (main was compiled and its key
   check and tool-crash handling tested in a scratch checkout.)

Question for the owner: the newest research stays in full in every
prompt until the next research, even days later on another topic
(a deep one is ~4.5k tokens). Want an age limit (e.g. full only for a
few hours, then one line)? Not built.

Not tested live: A's spoken line and bubble (avoided sound while the
owner slept), and C with real Perplexity results.
