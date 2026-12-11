"""Live loop pieces (M4, T4.6; owner 2026-12-10 «глаза знают приложение»): what is on screen, when to take a
frame, and which frame waits for the eyes."""
import pytest

from most.live.kind import Screen, classify
from most.live.trigger import Queue, Trigger


# ---------- what is on screen: from process, title and address, not pixels ----------

@pytest.mark.parametrize("proc,title,url,want", [
    ("firefox.exe", "Carnot cycle - YouTube — Mozilla Firefox", "www.youtube.com/watch?v=abc", ("feed", "youtube", "video")),
    ("chrome.exe", "Shorts - YouTube", "https://www.youtube.com/shorts/xyz", ("feed", "youtube", "video")),
    ("firefox.exe", "YouTube — Mozilla Firefox", "www.youtube.com/", ("feed", "youtube", "grid")),
    ("firefox.exe", "carnot - YouTube", "www.youtube.com/results?search_query=carnot", ("feed", "youtube", "grid")),
    ("firefox.exe", "Instagram", "www.instagram.com/", ("feed", "instagram", "feed")),
    ("firefox.exe", "Instagram", "www.instagram.com/reels/C1x/", ("feed", "instagram", "video")),
    ("chrome.exe", "TikTok", "https://www.tiktok.com/foryou", ("feed", "tiktok", "video")),
    ("chrome.exe", "Home / X", "https://x.com/home", ("feed", "x", "feed")),
    ("chrome.exe", "reddit", "https://www.reddit.com/r/physics/", ("feed", "reddit", "feed")),
    ("Telegram.exe", "Telegram", None, ("feed", "telegram", "chat")),
    ("firefox.exe", "Telegram Web", "web.telegram.org/k/#@durov", ("feed", "telegram", "chat")),
    ("WhatsApp.exe", "WhatsApp", None, ("feed", "whatsapp", "chat")),
    ("chrome.exe", "VK", "https://vk.com/feed", ("feed", "vk", "feed")),
])
def test_known_feeds(proc, title, url, want):
    s = classify(proc, title, url)
    assert (s.mode, s.app, s.kind) == want and s.eyes


@pytest.mark.parametrize("proc,title,url", [
    ("Code.exe", "main.py - Local_hack_2026 - Visual Studio Code", None),
    ("WindowsTerminal.exe", "PowerShell", None),
    ("idea64.exe", "project", None),
    ("firefox.exe", "Two Sum - LeetCode", "leetcode.com/problems/two-sum/"),
    ("firefox.exe", "Overleaf", "www.overleaf.com/project/1"),
    ("firefox.exe", "Cogito", "127.0.0.1:8765/#reader/3/12/"),
])
def test_work_closes_the_eyes(proc, title, url):
    s = classify(proc, title, url)
    assert s.mode == "work" and not s.eyes


def test_a_site_of_the_library_is_work():
    s = classify("firefox.exe", "Lecture 5", "moodle.tum.de/course/view.php?id=1", work_sites=("moodle.tum.de",))
    assert s.mode == "work"


@pytest.mark.parametrize("proc,title,url", [
    ("firefox.exe", "Inbox - Gmail", "mail.google.com/mail/u/0/"),
    ("chrome.exe", "Online-Banking", "https://banking.example.de/"),
    ("explorer.exe", "Downloads", None),
    ("firefox.exe", "Some blog", "someblog.example.com/post/1"),
])
def test_everything_else_is_not_looked_at(proc, title, url):
    s = classify(proc, title, url)
    assert s.mode == "other" and not s.eyes


def test_the_feed_list_is_editable():
    assert classify("chrome.exe", "Pinterest", "https://www.pinterest.com/", feeds={"pinterest.com": ("pinterest", "grid")}).eyes
    assert not classify("chrome.exe", "YouTube", "https://www.youtube.com/", feeds={}).eyes


# ---------- when to take a frame ----------

YT_GRID = Screen("feed", "youtube", "grid")
YT_VIDEO = Screen("feed", "youtube", "video")
WORK = Screen("work", None, None)


def test_grid_frame_after_scroll_and_one_second_of_quiet():
    t = Trigger()
    t.screen(YT_GRID, now=0.0)
    t.scroll(now=1.0)
    t.scroll(now=1.3)
    assert not t.due(now=2.0)            # 0.7 s of quiet
    assert t.due(now=2.35)               # 1.05 s after the last scroll
    assert not t.due(now=3.0)            # one frame per stop, not one per tick
    t.scroll(now=10.0)
    assert t.due(now=11.1)


def test_grid_without_scrolling_takes_no_frame():
    t = Trigger()
    t.screen(YT_GRID, now=0.0)
    assert not any(t.due(now=x) for x in (1.0, 5.0, 30.0))


def test_video_frame_after_two_seconds_then_every_twelve():
    t = Trigger()
    t.screen(YT_VIDEO, now=0.0)
    assert not t.due(now=1.5)
    assert t.due(now=2.1)
    assert not t.due(now=8.0)
    assert t.due(now=14.2)
    assert t.due(now=26.3)


def test_work_stops_everything_at_once():
    t = Trigger()
    t.screen(YT_GRID, now=0.0)
    t.scroll(now=1.0)
    t.screen(WORK, now=1.5)              # switched to VS Code before the quiet second ended
    assert not t.due(now=2.5) and t.closed


def test_coming_back_to_a_feed_starts_fresh():
    t = Trigger()
    t.screen(YT_VIDEO, now=0.0)
    t.screen(WORK, now=1.0)
    t.screen(YT_VIDEO, now=5.0)
    assert not t.due(now=6.5) and t.due(now=7.1)


# ---------- one place in the queue: the longest dwell wins ----------

def test_a_waiting_frame_is_replaced_only_by_one_looked_at_longer():
    q = Queue()
    q.offer("frame A", dwell_s=1.2)
    q.offer("frame B", dwell_s=0.4)      # scrolled past quickly: A keeps its place
    assert q.take() == "frame A" and q.take() is None
    q.offer("frame C", dwell_s=1.0)
    q.offer("frame D", dwell_s=3.0)
    assert q.take() == "frame D"


def test_work_clears_the_queue():
    q = Queue()
    q.offer("frame A", dwell_s=2.0)
    q.clear()
    assert q.take() is None


def test_a_video_screen_knows_which_video():
    """#50: another video is another screen (a new wait); the same video at another moment is not."""
    a = classify("firefox.exe", "A - YouTube", "www.youtube.com/watch?v=abc&t=10")
    assert a != classify("firefox.exe", "B - YouTube", "www.youtube.com/watch?v=xyz")
    assert a == classify("firefox.exe", "A (2) - YouTube", "www.youtube.com/watch?v=abc&t=55")
    assert classify("chrome.exe", "Shorts", "https://www.youtube.com/shorts/x1") != classify("chrome.exe", "Shorts", "https://www.youtube.com/shorts/x2")
    assert classify("chrome.exe", "YouTube", "https://www.youtube.com/").page is None  # a grid is one screen while it scrolls
