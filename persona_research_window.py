"""Persona research window — a research result in full, with live links.

The chat bubble is for a spoken-size answer. When a persona thinks the
owner will want more, it calls the show_research tool, and its whole
research result (the answer, then the numbered sources) opens in its own
"Research from Sal" window beside the chat window. The links in it open in
the owner's own browser, not in Persona's Chromium.

The hub remembers which file each persona last showed; the page asks for
it when it opens, and again on a "research" notice from the hub. The text
itself comes from the saved file (see persona_research_files.py), so it
costs the persona nothing in its prompt.
"""

import subprocess
import time
from urllib.parse import quote

import httpx

from persona_side_window import show_window as show_side_window
import persona_research_files


# ─── Configuration ────────────────────────────────────────────────────────────

RESEARCH_WINDOW_PREFIX = "Research from "    # + persona, e.g. "Research from Sal"
RESEARCH_WINDOW_WIDTH  = 1200

# 127.0.0.1, not localhost: Chromium keeps zoom per host name, and
# localhost is zoomed for the chat window (same as the alert window).
RESEARCH_WINDOW_URL = "http://127.0.0.1:8400/ui/persona_research.html?persona="

# Opening a link: how long to wait for xdg-open to report a failure, how
# long Firefox gets to put the tab up before its window is raised, and how
# long the page check may take.
XDG_OPEN_WAIT_SECONDS = 3
RAISE_DELAY_SECONDS   = 0.5
PAGE_CHECK_SECONDS    = 5

# The browser's X11 window class, for raising it after a link opens.
BROWSER_WINDOW_CLASS = "firefox"

# Only these answers mean the page is really gone. Others, such as 403 and
# 429, are often a site refusing automated requests while the page is fine
# in the browser, so they are not reported.
PAGE_GONE_CODES = (404, 410)


# ─── What Each Persona Last Showed ────────────────────────────────────────────

# Persona display name -> research file name, e.g. "Sal" -> "2026-12-22-...md"
shown = {}


def choose(persona: str, name: str) -> str:
    """
    Remember which research file this persona is showing: the one named,
    or its newest if no name is given. Returns the file name, or "" if the
    persona has no research to show.
    """
    if not name:
        newest = persona_research_files.recent_research(persona)
        if not newest:
            return ""
        name = newest[0]["name"]

    text = persona_research_files.read_research(name)
    if text.startswith("No research file named"):
        return ""

    shown[persona] = name
    return name


def shown_research(persona: str) -> dict:
    """The research this persona is showing, as {"name", "text"}; both "" if none."""
    name = shown.get(persona, "")
    if not name:
        return {"name": "", "text": ""}

    return {"name": name, "text": persona_research_files.read_research(name)}


# ─── The Window and the Links ─────────────────────────────────────────────────

def window_title(persona: str) -> str:
    """The research window's title for this persona, e.g. "Research from Sal"."""
    return RESEARCH_WINDOW_PREFIX + persona


def show_window(persona: str, chat_title: str) -> None:
    """Bring this persona's research window forward, opening it beside the chat window first if needed."""
    url = RESEARCH_WINDOW_URL + quote(persona)
    show_side_window(window_title(persona), url, RESEARCH_WINDOW_WIDTH, chat_title)


def start_browser(url: str) -> str:
    """
    Hand a web address to the owner's default browser via xdg-open.
    Returns "" if it worked, or what went wrong. xdg-open may keep running
    while it starts the browser, so still running after
    XDG_OPEN_WAIT_SECONDS counts as working.
    """
    try:
        opener = subprocess.Popen(["xdg-open", url],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        return "xdg-open is not installed"

    try:
        exit_code = opener.wait(timeout=XDG_OPEN_WAIT_SECONDS)
    except subprocess.TimeoutExpired:
        return ""

    if exit_code != 0:
        return "the browser didn't start (xdg-open exit code " + str(exit_code) + ")"

    return ""


def raise_browser() -> None:
    """
    Bring the browser window that got the new tab to the front: the
    topmost one in the window manager's stacking order, which is the one
    the owner used last. X11 only (xprop, xdotool, wmctrl); does nothing
    if any of them is missing.
    """
    time.sleep(RAISE_DELAY_SECONDS)

    try:
        stacking = subprocess.check_output(
            ["xprop", "-root", "_NET_CLIENT_LIST_STACKING"],
            stderr=subprocess.DEVNULL, timeout=2,
        ).decode()

        browser_ids = subprocess.check_output(
            ["xdotool", "search", "--class", BROWSER_WINDOW_CLASS],
            stderr=subprocess.DEVNULL, timeout=2,
        ).decode().split()
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return

    # The stacking list runs bottom to top, in hex: "... # 0x2c00019, 0x3e00003".
    # xdotool gives decimal ids, and also lists hidden helper windows, which
    # the stacking list leaves out.
    stacked = [int(word.strip(","), 16) for word in stacking.split("#")[-1].split()]
    browser = [int(window_id) for window_id in browser_ids]

    topmost = ""
    for window_id in stacked:
        if window_id in browser:
            topmost = hex(window_id)

    if topmost:
        subprocess.run(["wmctrl", "-i", "-a", topmost], timeout=2)


def check_page(url: str) -> str:
    """
    Ask the website for the page once, the way the browser will. Returns
    "" if it seems fine, or what is wrong: the page is gone (404, 410) or
    the site can't be reached. Other refusals are not reported (see
    PAGE_GONE_CODES).
    """
    headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"}

    try:
        answer = httpx.get(url, headers=headers, follow_redirects=True,
                           timeout=PAGE_CHECK_SECONDS)
    except httpx.TimeoutException:
        return "the site didn't answer within " + str(PAGE_CHECK_SECONDS) + " seconds"
    except httpx.HTTPError as problem:
        return "the site couldn't be reached (" + type(problem).__name__ + ")"

    if answer.status_code in PAGE_GONE_CODES:
        return "the page answered " + str(answer.status_code) + " " + answer.reason_phrase

    return ""


def open_link(url: str) -> dict:
    """
    Open a web address in the owner's own browser, bring that browser
    forward, then check the page. Only http and https addresses are
    opened. Returns {"opened": True or False, "problem": "" or what went
    wrong}; a problem with the page itself comes with "opened": True,
    since the browser still shows it.
    """
    if not (url.startswith("http://") or url.startswith("https://")):
        return {"opened": False, "problem": "only http and https links are opened"}

    problem = start_browser(url)
    if problem:
        print("open_link: " + problem)
        return {"opened": False, "problem": problem}

    raise_browser()

    problem = check_page(url)
    if problem:
        print("open_link: " + url + ": " + problem)

    return {"opened": True, "problem": problem}
