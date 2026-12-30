# 2026-12-26 — Lemonade downloads (step 1 of 3 done)

Branch `lemonade-downloads`, stacked on `mic-direction` (needs the Lemonade
provider, which isn't on main yet).

## Goal

Search Hugging Face and ModelScope and download models into Lemonade from a
Persona page, without the browser doing the download (the owner closes the
browser to close all windows).

## Design (approved 2026-12-26)

- **Where:** a third view, "Get models", in the Persona Models window, beside
  Changes / All models.
- **Search:** the custom search list, asking Lemonade as you type (3 letters
  minimum, 50 results maximum). Searching `gguf` gives a "most popular" list,
  so the view can open on that. Hugging Face's "total" only repeats the
  limit; don't show it.
- **Versions:** clicking a repository lists its variants with sizes and the
  free disk space; greyed out when it won't fit.
- **Download:** Lemonade owns it, so it keeps going without the page.
- **Downloads strip:** progress, Pause / Resume / Cancel, rebuilt from
  Lemonade's list when the window opens.
- **Finish:** the hub watches (Lemonade forgets a finished job after 30 s),
  System announces it, and it must not be announced again as "new" at the
  next startup check.
- **Left out of version one:** deleting models, update checks, non-GGUF
  models, gated models.

## Built (step 1): commits f4807dd, 4ba0481

- `persona_lemonade_downloads.py`: search, variants, free_bytes,
  start_download, resume, pause, cancel, remove, model_info.
- Hub routes: `GET /lemonade/search`, `GET /lemonade/variants`,
  `POST /lemonade/download`, `GET /lemonade/downloads`,
  `POST /lemonade/downloads/control` (pause, resume, cancel, remove).

## Learned from Lemonade (tested live)

- The API is at `http://127.0.0.1:13305/api/v1/...`. The docs are in
  `/usr/share/lemonade-server/resources/docs/api/lemonade.md`.
- Use `stream: true, subscribe: false`, or closing the connection cancels
  the download.
- Names are `user.<owner>-<repo>-<variant>`. Lemonade's model list shows
  them without `user.`. A clash with a different checkpoint or source is
  refused.
- **Resume** = pull again by name only; it continues from the `.partial`
  file.
- **Cancel** leaves the `.partial` file. Persona's cancel waits for the
  download to stop, removes the job, then deletes the model. It skips the
  delete when the model was already complete.
- Requests use checkpoints by role, as the built-in models do: `main`,
  `mmproj`, and the variant's `draft` (MTP).
- Lemonade matches by file: built-in entries that use the same file show as
  downloaded. The "already have it" ✓ must compare files, not names.
- Free space: `GET /system-info` → `model_storage.free_bytes`.

## Where we stopped

- Downloaded and kept: **Gemma 4 12B Q4_K_M** (7.2 GB, with vision + MTP),
  listed as `unsloth-gemma-4-12b-it-GGUF-Q4_K_M`.
- Test models **deleted** (owner's OK, 2026-12-26): the two Qwen3-0.6B and
  two SmolVLM-256M downloads, plus the built-in Qwen3-0.6B-GGUF / -HRX that
  only showed as downloaded because they shared the test file. All taken off
  the saved Lemonade list (backup: `lemonade.json.bak-2026-12-26`), which now
  matches Lemonade's exactly.
- Kept: Gemma 4 12B Q4_K_M, Inkling-2-Mini UD-Q8_K_XL (unsloth) and Q8_0
  (ggml-org).
- **Owner, on the finish announcement:** System's bubble bringing the chat
  window forward is the right interface for now; no pop-up alert window
  needed. Two built-in
  Qwen3-0.6B entries show as downloaded only because they share its file.
- **Live tests, 2026-12-30** (owner at the screen, Qwen4-35B-A3B Q8_0, 61 GB):
  1. PASS: closing the Models window during a download. It kept going.
  2. PASS: closing the chat window, which shut Persona down, during a
     download. It kept going, and the progress bar was back and moving
     after Persona was started again.
  3. PROBLEM: restarting Lemonade during a download. Lemonade forgets the
     download (its list comes back empty) and Persona announces nothing.
     The partial file stays on disk, and clicking Download again resumes
     from it.
  4. PASS: Sal answered on a downloaded model (Lemonade, Gemma 4 12B
     Q4_K_M); the bubble's info line named it.
- **To look into after the tests:**
  - Cancel took the paused download off the list but left the finished
    first part (38 GB) on disk, where no window shows it.
  - A download that vanishes from Lemonade's list should be announced.
  - "show models" opened the Models window, but the owner saw no response;
    it was behind the terminal. Did it open on top and get covered?
  - Personas tab: the owner missed Apply twice. The unapplied-changes box
    appears on picking another persona, not on leaving the tab.

- **Owner's wish, 2026-12-30 (not built):** local providers should look
  different in the Personas tab's provider list. First guess: name in bold
  with "local" after it. Later, servers on other machines on the network
  would be listed too, e.g. "Unsloth LAN TMA-1". Open to other looks.

## Step 2 built (741715d): Get models view

- The owner tried it on 2026-12-26 and **really likes the versions list
  opening under a model**. Downloaded Inkling-2-Mini UD-Q8_K_XL (21.9 GB)
  from it; it finished.

## Step 3 built: downloads strip, watcher, announcement

- **Page:** a downloads strip at the top of Get models, with a progress bar,
  "3.2 GB of 7.6 GB · 42 %", and Pause / Resume / Cancel (Try again / Remove
  for failed ones). It looks every 2 s while Get models is showing. Rows are
  updated in place, so a click can't be lost to a redraw. The version line
  that started a download follows it ("downloading, 42 %" → "✓ downloaded";
  "cancelled" brings its Download button back).
- **Hub:** `watch_lemonade_downloads` looks every 5 s
  (`persona_lemonade_downloads.news()`, tests in
  `tests/test_lemonade_news.py`, 8 of 8 pass). When a download finishes it
  joins the saved Lemonade list (Personas picker; no "new" announcement next
  startup), and System says "Lemonade finished downloading …". A failure is
  announced with its reason. Cancels are not announced.
- **Checked headless through the real page:** Download, Pause, Resume,
  finish, and Cancel with the partial file deleted.
- **Fixed on the way (own commit bf8f50b):** since 2bfc60a, the startup check
  only announced new models when some had also gone. (Today's earlier
  downloads are already on the saved list, so nothing is announced again.)
- **Review fixes (after 049ef36):**
  - "Try again" after a failure is followed again, so its finish is
    announced.
  - Failures Lemonade still keeps aren't re-announced after a hub restart.
  - System waits for any reply in progress (`reply_lock`) before speaking.
  - Finishes are printed to hub.log.
  - A failed button request keeps its message on screen.
  - Checked: cancelling one version doesn't delete a vision file another
    downloaded version shares (SmolVLM-256M, Q8_0 kept its mmproj).
  - Tests: 10 of 10.

## Size facts in search results (owner's wish: size over popularity)

- Each result shows "35 B params · 1 M context"; the download count is in
  the hover tooltip only.
- Parameters come from the **name** first ("35B" in Qwen4-35B-A3B, "256M";
  not "A3B" or "E4B"). Hugging Face's count is the fallback, from one extra
  call to its own model search with only the search text, Hugging Face only.
  It reads one GGUF file per repository, sometimes the vision helper
  (26.8 M for a 35B model), so counts under 0.5 B are ignored.
- The context length comes from Hugging Face only, so ModelScope rows show
  parameters from the name.
- **No "~GB at Q4" estimate:** tried and dropped. Qwen4-35B's Q4 files are
  35–36 GB, where 35 B would suggest 21. Exact sizes are in the versions
  list.

## Later UI tweaks pass (owner's notes, once the functions are done)

- The feedback text after Download ("downloading as …") is **too dim** to
  read comfortably. The owner has no fix in mind yet.
- Long model names **wrap**. Widening the window fixes that, but then
  leaves a big empty column to the right of the Download buttons.
- "downloading as …" never changes yet; step 3 should turn it into
  progress and then "✓ downloaded".

## Next

- Steps 1-3 are built and the live tests are done (2026-12-30).
- The fixes and the provider-list wish under "To look into" above.
- The later UI tweaks, then a merge plan (this branch also carries
  local-models, personas-tab and model-changes).
