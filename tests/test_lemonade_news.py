#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "httpx",
#     "python-dotenv",
# ]
# ///

"""Lemonade download watching tests: does the hub's watcher report a
finished or failed download once, and only once, and stay quiet about
downloads that are still going or that the owner cancelled?

Service-free: news() is given made-up download lists, and model_info (the
one question it asks Lemonade itself) is swapped for a stand-in.

Usage: tests/test_lemonade_news.py      (exit code 0 = every test passed)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import persona_lemonade_downloads as downloads


# ─── Stand-ins ────────────────────────────────────────────────────────────────

# What the stand-in model_info answers, by model name.
models_here = {}


def fake_model_info(model_name: str) -> dict | None:
    """Answer like Lemonade's GET /models/{name}, from models_here."""
    return models_here.get(model_name)


downloads.model_info = fake_model_info


def job(status: str, name: str = "user.unsloth-test-GGUF-Q4_K_M", error: str = "") -> dict:
    """One entry of Lemonade's download list."""
    entry = {
        "id":         "model:" + name,
        "model_name": name,
        "status":     status,
    }
    if error:
        entry["error"] = error
    return entry


# ─── Tests ────────────────────────────────────────────────────────────────────

def running_download_is_not_news():
    """A download still going, or paused, isn't reported."""
    seen = {}
    assert downloads.news(seen, [job("downloading")]) == []
    assert downloads.news(seen, [job("paused")]) == []


def finished_download_is_told_once():
    """A finished download is reported once, though Lemonade lists it for 30 seconds."""
    seen = {}
    downloads.news(seen, [job("downloading")])

    first  = downloads.news(seen, [job("completed")])
    second = downloads.news(seen, [job("completed")])

    assert len(first) == 1
    assert first[0]["what"] == "finished"
    assert second == []


def finished_between_looks_is_told():
    """Going last time, gone from the list now, and downloaded: it finished."""
    seen = {}
    downloads.news(seen, [job("downloading")])
    models_here["user.unsloth-test-GGUF-Q4_K_M"] = {"downloaded": True}

    happened = downloads.news(seen, [])

    assert len(happened) == 1
    assert happened[0]["what"] == "finished"
    models_here.clear()


def removed_between_looks_is_not_news():
    """Going last time, gone now, and not downloaded: removed, not finished."""
    seen = {}
    downloads.news(seen, [job("downloading")])

    assert downloads.news(seen, []) == []


def failed_download_is_told_with_its_reason():
    """A failed download is reported once, with Lemonade's reason."""
    seen = {}
    downloads.news(seen, [job("downloading")])

    first  = downloads.news(seen, [job("error", error="disk full")])
    second = downloads.news(seen, [job("error", error="disk full")])

    assert first == [{"what": "failed", "model_name": "user.unsloth-test-GGUF-Q4_K_M",
                      "error": "disk full"}]
    assert second == []


def cancelled_download_is_not_news():
    """The owner cancelled it, so there's nothing to tell."""
    seen = {}
    downloads.news(seen, [job("downloading")])

    assert downloads.news(seen, [job("cancelled")]) == []


def finished_while_hub_was_down_is_told():
    """Never seen going (the hub restarted), but listed as finished: still told."""
    seen = {}
    happened = downloads.news(seen, [job("completed")])

    assert len(happened) == 1


def try_again_after_failure_is_told():
    """Failed, tried again, finished: the finish is news."""
    seen = {}
    downloads.news(seen, [job("downloading")])
    downloads.news(seen, [job("error", error="network")])
    downloads.news(seen, [job("downloading")])

    happened = downloads.news(seen, [job("completed")])

    assert len(happened) == 1
    assert happened[0]["what"] == "finished"


def old_failure_is_quiet_after_restart():
    """A failure Lemonade still keeps when the hub starts was told before the restart."""
    seen = {}

    assert downloads.news(seen, [job("error", error="network")], first_look=True) == []
    assert downloads.news(seen, [job("error", error="network")]) == []


def listed_name_drops_user_prefix():
    """The Personas picker shows names without "user."."""
    assert downloads.listed_name("user.unsloth-test-GGUF-Q4_K_M") == "unsloth-test-GGUF-Q4_K_M"
    assert downloads.listed_name("Qwen3-0.6B-GGUF") == "Qwen3-0.6B-GGUF"


# ─── Running ──────────────────────────────────────────────────────────────────

TESTS = (
    running_download_is_not_news,
    finished_download_is_told_once,
    finished_between_looks_is_told,
    removed_between_looks_is_not_news,
    failed_download_is_told_with_its_reason,
    cancelled_download_is_not_news,
    finished_while_hub_was_down_is_told,
    try_again_after_failure_is_told,
    old_failure_is_quiet_after_restart,
    listed_name_drops_user_prefix,
)


def main() -> int:
    """Run every test, print each result, and answer 0 if all passed."""
    failed = 0

    for test in TESTS:
        try:
            test()
            print("pass  " + test.__name__)
        except AssertionError as problem:
            failed = failed + 1
            print("FAIL  " + test.__name__ + "  " + str(problem))

    print(str(len(TESTS) - failed) + " of " + str(len(TESTS)) + " passed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
