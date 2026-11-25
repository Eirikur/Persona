# 2026-11-24 — Persona prompt files and templates

Branch `persona-files`, made from `main` at db8a5fd. Design talked through
with the owner on 2026-11-24. Nothing built yet when this was written.

## Why

- A persona's prompt is one string, `system_prompt`, in
  `~/.config/persona/state.json`. The owner has promised not to hand-edit
  that file (the hub rewrites it), so there is no comfortable way to
  write a prompt. A text file edited in Emacs is.
- Sal and Hal are meant to be identical apart from their descriptions
  (later, their sex), as a small experiment. Writing the shared part
  twice would let them drift apart. One source of truth: a template.
- Later, the template is also the "circle" of personas trusted with
  personal details: those details go in the template's prompt, and the
  task personas, not built from it, never see them.

## Design

### Prompt files

- Each persona can have `personas/<folder>/prompt.md` in the repo, under
  git, so every prompt change is in the history.
- `<folder>` is the persona's display name in lower case: Sal (internal
  key `default`) is `personas/sal/`, Hal is `personas/hal/`.
- The file is read on every reply, so a saved edit is used by the next
  reply, with no restart.
- The file wins. The `system_prompt` in state.json is used only when the
  persona has no file, so personas move over one at a time and nothing
  breaks halfway. Once a file exists, the JSON text for that persona is
  ignored; Backstage shows what was really sent.
- Only the prompt moves out. Voice, font, provider, tools and the rest stay
  in state.json, waiting for the settings editor (a later task).
- Collected data (for example a full record of conversations with the
  owner) is a later idea. It would go in a data folder outside git, such as
  `~/.local/share/persona/<folder>/`, not under `personas/`.

### Templates

- A template is only a folder with a prompt file: `personas/al/prompt.md`.
  It has no entry in state.json, so it can't be loaded, can't show in the
  roster, and has no voice. Al is the first template.
- A persona built from a template gets its own prompt first (identity:
  name, sex, expertise), then a blank line, then the template's prompt
  (shared: how to talk). The prompt adds on; it does not replace.
  (First built template-first; the owner asked for identity first.)
- One level only: a template can't name a template of its own.
- In this build a template carries only a prompt. Inheriting other fields
  (voice, provider, tools) waits for the settings editor.
- Name and wake words are always the persona's own.

### Where the "built from" link lives — question for the owner

Option A, a field in state.json: `"template": "al"`.
- Matches the owner's first idea ("base-persona").
- But `load()` builds each persona with `Persona(**v)`, which fails on a key
  it doesn't know, so a hub on main or an older branch would crash at
  startup once this branch writes the field (the state.json drift seen
  before).
- And with no route or UI to set it, linking Sal to Al means stopping the
  hub and editing state.json, which the owner has promised not to do.

Option B, a file in the persona's folder: `personas/sal/template`,
containing the one word `al`.
- Edited in Emacs like the prompt, no change to the state.json format, and
  no older-branch crash.
- Everything about Sal's prompt is in one folder.

Recommended: B. Step 2 does not depend on the answer; step 3 does.

**Decided 2026-11-24: B for now.** The owner sees it as temporary. To do
later: once main is safe without it (main's hub knows a `template` field,
so the state.json drift can't crash it, and the settings editor can set
it), move the link into state.json (option A) and remove the
`personas/<folder>/template` file code.

### One function builds the prompt

- A new small file, `persona_prompts.py`, has one function that returns a
  persona's base prompt: template text plus own text, or the state.json
  text when there is no file. The hub then adds the mem0 and overheard
  blocks as today.
- The joined text is never assigned to `persona.system_prompt`. `save()`
  writes the whole state with `asdict()`, so a joined prompt stored there
  would be copied into state.json by the next save, and the template link
  would quietly stop mattering.
- The three places in `persona_hub.py` that read `persona.system_prompt`
  today all switch to the function:
  - `:349` the LLM warm-up at startup,
  - `:1369` the `/think` route,
  - `:1900` the normal reply.

### When something is missing

- Sal names a template whose `prompt.md` is missing or unreadable: her own
  prompt is still used, and a line goes to hub.log and the Trace tab
  ("Sal: template al has no prompt.md"), the same way as the overhear line.
  Half a prompt never goes out silently.
- A persona's own `prompt.md` unreadable: the state.json text is used, with
  the same kind of line.

## Steps (commit each)

1. This note.
2. Prompt files: `persona_prompts.py`, the hub's three reads switched over,
   fallback to state.json. Test: no files yet, so every prompt is
   unchanged (compare Backstage before and after); then add
   `personas/sal/prompt.md` with Sal's current text plus a marker line, and
   check the next reply's prompt in Backstage.
3. Templates, with the link stored as the owner decides (A or B). Test: Al
   missing (a Trace line, Sal still answers), then Al present.
4. Move Sal's and Hal's text into files, write Al's shared part, try it
   live by voice.

## Later, not in this build

- Personal details in Al's prompt (circles idea 4, accepted).
- mem0 per circle (5), overhearing respecting circles (7), mem0 on/off per
  persona (8).
- Field inheritance for templates, with the settings editor.

## Where it stopped (2026-11-24, evening)

- Steps 1-4 built and committed on `persona-files` (not merged, not pushed).
- Files: `personas/al/prompt.md` (shared: voice assistant, general
  researcher, short spoken replies), `personas/sal/` (prompt.md: Salice,
  female, PhD in Library Science; template: al), `personas/hal/`
  (prompt.md: Hal, male, systems and networking expert; template: al).
- Order: the persona's own prompt first, then Al's. Owner checked both in
  Backstage: "This seems to be working."
- Tested: no files (prompts unchanged), Sal's file with a marker word
  (she said it), template named but Al missing (red Trace/hub.log line,
  Sal answered on her own prompt), Al present, identity-first order.
- Owner wants to test more later before merging.
- Known gaps, not in this build: Hal has no tools in state.json (Sal has
  news_read and research), so he can't look things up; mem0 is shared by
  all personas (circles ideas 5 and 8); the template link moves into
  state.json later (see "Decided" above).
