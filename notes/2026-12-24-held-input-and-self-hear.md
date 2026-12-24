# Held input and self-hear — 2026-12-24

Branch `model-changes`.


## Built today

- **Waiting bubbles** (8841446). Voice input heard while a persona talks
  is held and replayed afterwards (see notes/2026-10-12-speak-over-queue.md).
  It used to get no bubble until replayed, so with slow local models the
  owner saw several persona bubbles with none of their own words between.
  Now it shows at once, dim and dashed, labelled "· waiting", where it was
  said. It turns ordinary when replayed. If its turn comes while muted, it
  is struck through ("· dropped (muted)"); before, that replay vanished.
- **Blank lines trimmed** from the start and end of replies (749c990):
  Qwen begins answers with them, and persona bubbles keep line breaks.


## Not built: self-hear gap

Seen 2026-12-24: Sal's whole reply came back as a "You" bubble.

The verdict "did this recording hear a persona?" is taken at
`/recording_start` only (`recording_heard_persona = speaking or
just_stopped`). A recording that starts a moment *before* the persona
talks, and stays open through the reply (the voice detector keeps hearing
her), is judged "no", so the echo check never runs.

Proposed fix: in `/recording_stop`, also count it as hearing a persona if
one is speaking now, or `last_spoke > recording_began`. The existing rules
then apply (echo dropped, owner's own words held).


## Open: should input be held at all?

The owner's experience (2026-12-24): holding input while a persona talks
gets confusing in quick dialog, especially when local models make replies
slow and the held inputs pile up. Delayed speech is known to confuse people
(the owner's college experiments with a variable-delay echo).

Not decided. Waiting bubbles make the delay visible; whether to change
the policy itself (for example interrupt, or drop stale held input) is the
owner's call. Related: the "check reply pipeline" test on the Test tab
measures the latency that causes the pile-up.

Also noticed: when a held input ends after the persona is done,
hold_input() replays it at once, even if another replay is still in
flight, so two can run together (seen in the log 2026-12-23).
