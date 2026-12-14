# Proposal: a failed reply is never silent (2026-12-13)

Status: PROPOSAL ONLY. Nothing here is in the code yet; waiting for approval.

## What happens today

When the model call fails (bad key, provider down, LLM service down):

1. persona_llm.py: `client.chat.completions.create()` raises
   (e.g. `openai.AuthenticationError: 401 User not found`). Nothing catches
   it, so FastAPI answers the hub with a bare **500**. The real reason stays
   in logs/llm.log.
2. persona_hub.py `llm()`: `r.raise_for_status()` raises on that 500.
3. `reply_as()` doesn't catch it, so `remember_exchange()` never runs:
   the question isn't in Sal's history.
4. `/converse` answers the chat page with a 500. The page shows nothing.

So: no bubble, no sound, and on the next turn ("what happened?") Sal
replays 0 earlier messages, so she can't even know there was a question.

## Why the persona can't report this herself

The research fix works because the *tool* fails while the *model* still
works: the tool hands Sal a note and Sal speaks. Here the model itself is
what failed, so Sal has no voice this turn. Someone who doesn't need a
model must speak: System, with fixed words (`say_summary` only needs TTS).

The "in-tool" part is step C below: the failure is written into Sal's own
history, the way a tool result is, so on her *next* working turn she knows
what went wrong and can answer "what happened?" herself.

## The change, in three parts

### A. persona_llm.py — send the real reason, not a bare 500

Around the model call in `chat()`:

```python
        try:
            response = await client.chat.completions.create(**kwargs)

        except openai.APIStatusError as refused:
            # The provider answered, but said no (bad key, unknown model,
            # out of credit). 502: the trouble is past us, at the provider.
            reason = PROVIDER_NAMES.get(req.provider, req.provider) + " refused: " + str(refused)
            raise HTTPException(status_code=502, detail=reason)

        except openai.APIConnectionError as no_answer:
            reason = PROVIDER_NAMES.get(req.provider, req.provider) + " did not answer: " + str(no_answer)
            raise HTTPException(status_code=502, detail=reason)
```

The hub then gets `{"detail": "OpenRouter refused: Error code: 401 - User not found."}`
instead of an empty 500.

### B. persona_hub.py — `reply_as()` catches the failure

```python
    try:
        response = llm(persona, system_prompt, messages, depth)

    except httpx.HTTPError as problem:
        reply_failed(pname, text, problem)
        return ""
```

and a new function, next to `reply_as()`:

```python
def reply_failed(pname: str, text: str, problem: Exception) -> None:
    """
    A persona's model call failed, so it can't speak for itself. Say so
    in every way the owner might notice: a red Trace line, System's voice
    and bubble (fixed words, no model needed), and the window raised.
    Then note the failure in the persona's own history, so on its next
    working turn it knows what happened.
    """
    reason = failure_reason(problem)
    name   = display_name(pname)

    print(f"[{pname}] reply failed: {reason}")
    emit("log", name + " couldn't reply: " + reason, error=True)

    say_summary(name + " couldn't answer. " + reason)
    announce_bubble("System", name + " couldn't answer")

    note = "(I couldn't answer this. My model call failed: " + reason + ")"
    persona_memory.remember_exchange(pname, text, note)
```

```python
def failure_reason(problem: Exception) -> str:
    """
    Plain words for why the LLM service call failed: the reason the
    service sent back if there is one, otherwise the kind of failure.
    """
    if isinstance(problem, httpx.HTTPStatusError):
        try:
            return problem.response.json()["detail"]
        except Exception:
            return "the LLM service answered " + str(problem.response.status_code)

    if isinstance(problem, httpx.TimeoutException):
        return "no reply within the time limit"

    return "the LLM service didn't answer (" + type(problem).__name__ + ")"
```

### C. What Sal sees next turn

Her replayed history then holds:

```
user:      sal, deep research please: what is richard gordon's hypothesis ...
assistant: (I couldn't answer this. My model call failed: OpenRouter refused:
            Error code: 401 - User not found.)
user:      sal, i saw no result?
```

So once the key is fixed, she can say "My last answer failed: OpenRouter
refused the key," and offer to try the question again.

## What it would look like on 2026-12-13

- Trace: red line `Sal couldn't reply: OpenRouter refused: Error code: 401 - User not found.`
- System says and shows: "Sal couldn't answer. OpenRouter refused: Error code: 401 - User not found."
- Window raised + desktop notification (only if the window isn't focused).
- `/converse` returns normally (no 500), so the page carries on.

## Open choices

- DECIDED 2026-12-13: System speaks a short reworded line ("Sal couldn't
  answer: the OpenRouter key was refused"); the raw provider text goes to
  Trace and the bubble. (Owner still thinking about the rest; not built.)
- Pop-up alert with an Okay button instead of / as well as speech?
