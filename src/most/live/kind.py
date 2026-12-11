"""What is on screen, from the active window's process, title and tab address - not from pixels
(docs/2-decisions.md, «Глаза знают приложение»)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

# site -> (app, kind of screen); a path can refine the kind (VIDEO_PATHS)
FEEDS: dict[str, tuple[str, str]] = {
    "youtube.com": ("youtube", "grid"), "instagram.com": ("instagram", "feed"), "tiktok.com": ("tiktok", "video"),
    "x.com": ("x", "feed"), "twitter.com": ("x", "feed"), "reddit.com": ("reddit", "feed"),
    "web.telegram.org": ("telegram", "chat"), "web.whatsapp.com": ("whatsapp", "chat"), "vk.com": ("vk", "feed"),
}
VIDEO_PATHS = {"youtube": ("/watch", "/shorts/"), "instagram": ("/reels/", "/reel/"), "vk": ("/clips", "/video")}
FEED_APPS = {"telegram.exe": ("telegram", "chat"), "whatsapp.exe": ("whatsapp", "chat")}

WORK_APPS = frozenset("""code.exe cursor.exe idea64.exe pycharm64.exe clion64.exe webstorm64.exe devenv.exe
windowsterminal.exe cmd.exe powershell.exe pwsh.exe wt.exe sublime_text.exe notepad++.exe obsidian.exe
texstudio.exe texworks.exe acrord32.exe sumatrapdf.exe""".split())
WORK_SITES = ("leetcode.com", "overleaf.com", "colab.research.google.com", "github.com", "stackoverflow.com",
              "chatgpt.com", "claude.ai", "codeforces.com", "hackerrank.com", "kaggle.com")
OWN = ("127.0.0.1", "localhost")  # the hub and its reader


@dataclass(frozen=True)
class Screen:
    mode: str               # "feed" | "work" | "other"
    app: str | None = None
    kind: str | None = None  # "video" | "grid" | "feed" | "chat"
    page: str | None = None  # which video, on a video screen: another one starts a new wait (docs/bugs.md #50)

    @property
    def eyes(self) -> bool:
        return self.mode == "feed"


def _parts(url: str | None):
    return urlsplit(url if "://" in url else "https://" + url) if url else None


def _host(url: str | None) -> tuple[str, str]:
    parts = _parts(url)
    if parts is None:
        return "", ""
    return (parts.hostname or "").lower().removeprefix("www."), parts.path or "/"


def _video_page(url: str | None, path: str) -> str:
    """The video's own address: path and ?v= (a timestamp or a playlist position is the same video)."""
    v = parse_qs(_parts(url).query).get("v")
    return path + (f"?v={v[0]}" if v else "")


def _site(host: str, sites) -> str | None:
    return next((s for s in sites if host == s or host.endswith("." + s)), None)


def classify(process: str, title: str, url: str | None, *, feeds: dict | None = None,
             work_sites: tuple[str, ...] = ()) -> Screen:
    proc = (process or "").lower()
    feeds = FEEDS if feeds is None else feeds
    if proc in WORK_APPS:
        return Screen("work")
    if proc in FEED_APPS and (feeds is FEEDS or any(a == FEED_APPS[proc][0] for a, _ in feeds.values())):
        return Screen("feed", *FEED_APPS[proc])
    host, path = _host(url)
    if host in OWN or _site(host, WORK_SITES + tuple(work_sites)):
        return Screen("work")
    site = _site(host, feeds)
    if site:
        app, kind = feeds[site]
        if any(path.startswith(p) for p in VIDEO_PATHS.get(app, ())):
            kind = "video"
        return Screen("feed", app, kind, _video_page(url, path) if kind == "video" else None)
    return Screen("other")
