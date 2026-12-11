"""Windows glue of the live loop (M4, T4.6): the foreground window, its address and page content rect, a frame of
that content (PrintWindow - works under other windows, nothing on disk) and the scroll input hook.

Measured 2026-12-10 (docs/test-results.md, spike 10): the page documents are found once per window (220-420 ms in
Firefox, spike 10г) and then read in 2-6 ms; the tab in front and its address are picked again only when the window
title changes (docs/bugs.md #62).
"""
from __future__ import annotations

import ctypes
import threading
import time
from collections import deque
from ctypes import wintypes
from pathlib import Path

from most.live.loop import Foreground

BROWSERS = frozenset({"chrome.exe", "firefox.exe", "msedge.exe", "opera.exe", "brave.exe", "browser.exe", "vivaldi.exe"})


def content_box(window: tuple[int, int, int, int], content: tuple[int, int, int, int] | None) -> tuple[int, int, int, int]:
    """The page content rect (screen coordinates) as a box inside the window's picture, clipped to it."""
    wl, wt, wr, wb = window
    if content is None:
        return (0, 0, wr - wl, wb - wt)
    l, t, r, b = content
    return (max(0, l - wl), max(0, t - wt), min(wr, r) - wl, min(wb, b) - wt)


# ---------------------------------------------------------------- the window in front

_user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None
_H = ctypes.c_void_p


def _process_name(hwnd) -> str:
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(_H(hwnd), ctypes.byref(pid))
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.restype = _H
    h = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        k32.QueryFullProcessImageNameW.argtypes = [_H, wintypes.DWORD, ctypes.c_wchar_p, ctypes.POINTER(wintypes.DWORD)]
        ok = k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size))
        return Path(buf.value).name if ok else ""
    finally:
        k32.CloseHandle.argtypes = [_H]
        k32.CloseHandle(h)


def _title(hwnd) -> str:
    n = _user32.GetWindowTextLengthW(_H(hwnd))
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(_H(hwnd), buf, n + 1)
    return buf.value


def _named(name: str, title: str) -> bool:
    """The window title is this document's name, maybe followed by the browser's own « — Mozilla Firefox»."""
    return bool(name) and (title == name or title.startswith(name + " — ") or title.startswith(name + " - "))


def active_document(names: list[str], title: str) -> int | None:
    """Which of a window's documents (by name) is the tab in front: the one named like the window title, the longest
    such name if several are. Firefox keeps every tab's document in the tree (docs/bugs.md #62)."""
    named = [i for i, name in enumerate(names) if _named(name, title)]
    return max(named, key=lambda i: len(names[i])) if named else None


def _area(rect) -> int:
    return max(0, rect[2] - rect[0]) * max(0, rect[3] - rect[1]) if rect else 0


def _address(v: str | None) -> bool:
    return bool(v) and " " not in v.strip() and ("://" in v or "." in v)


class _Uia:
    """The few accessibility calls the browser cache makes (a fake tree stands in for it in tests)."""

    def __init__(self) -> None:
        import uiautomation as auto
        from uiautomation import uiautomation as core
        self.auto, self.uia = auto, core._AutomationClient.instance().IUIAutomation

    def _all(self, hwnd: int, ctype: int) -> list:
        found = self.auto.ControlFromHandle(hwnd).Element.FindAll(4, self.uia.CreatePropertyCondition(30003, ctype))
        return [found.GetElement(i) for i in range(found.Length)]

    def documents(self, hwnd: int) -> list:
        return self._all(hwnd, 50030)

    def address_bar(self, hwnd: int):
        for ctype in (50003, 50004):  # ComboBox (Firefox), Edit (Chromium)
            for e in self._all(hwnd, ctype):
                if _address(self.value(e)):
                    return e
        return None

    def name(self, el) -> str:
        return el.CurrentName or ""

    def rect(self, el) -> tuple[int, int, int, int] | None:
        r = el.CurrentBoundingRectangle
        return (r.left, r.top, r.right, r.bottom) if r.right > r.left else None

    def value(self, el) -> str | None:
        try:
            return self.auto.Control.CreateControlFromElement(el).GetValuePattern().Value
        except Exception:  # noqa: BLE001 - no value pattern
            return None

    def links(self, doc) -> list[tuple[str, tuple[int, int, int, int], str | None]]:
        """Every link of the page: name, rect and address, in one cached query (120-230 ms in Firefox, spike 10г)."""
        if not hasattr(self, "_links"):
            cache = self.uia.CreateCacheRequest()
            for prop in (30005, 30001, 30045):  # Name, BoundingRectangle, Value (a link's address)
                cache.AddProperty(prop)
            self._links = (self.uia.CreatePropertyCondition(30003, 50005), cache)  # Hyperlink
        found = doc.FindAllBuildCache(4, *self._links)
        out = []
        for i in range(found.Length):
            e = found.GetElement(i)
            r = e.CachedBoundingRectangle
            try:
                href = e.GetCachedPropertyValue(30045)
            except Exception:  # noqa: BLE001 - a browser that gives no link addresses
                href = None
            out.append((e.CachedName or "", (r.left, r.top, r.right, r.bottom), href if isinstance(href, str) else None))
        return out


class _BrowserCache:
    """Per browser window: its tab documents, found once (220-420 ms); on a new title the one in front is picked again
    by name (a few ms), and the tree searched again only for a tab not seen yet. The address is that document's own
    value - the address bar is a fallback, it once said /watch on the home page (docs/bugs.md #62)."""

    def __init__(self, uia=None) -> None:
        self.by_hwnd: dict[int, dict] = {}
        self._uia = uia

    @property
    def uia(self):
        if self._uia is None:
            self._uia = _Uia()
        return self._uia

    def read(self, hwnd: int, title: str) -> tuple[str | None, tuple[int, int, int, int] | None]:
        for _ in range(2):  # the window changed under us: search its tree again, once
            try:
                return self._read(hwnd, title)
            except Exception:  # noqa: BLE001
                self.by_hwnd.pop(hwnd, None)
        return None, None

    def links(self, hwnd: int, title: str) -> list | None:
        """The links of the tab in front (screen/tree.py reads the cards from them), or None if the tree fails."""
        self.read(hwnd, title)
        c = self.by_hwnd.get(hwnd)
        if c is None or c["doc"] is None:
            return None
        try:
            return self.uia.links(c["doc"])
        except Exception:  # noqa: BLE001 - the page changed under us
            self.by_hwnd.pop(hwnd, None)
            return None

    def _pick(self, docs: list, title: str) -> int | None:
        return active_document([self.uia.name(d) for d in docs], title)

    def _read(self, hwnd: int, title: str):
        u = self.uia
        c = self.by_hwnd.get(hwnd)
        if c is None:
            c = self.by_hwnd[hwnd] = {"docs": u.documents(hwnd), "bar": None, "title": None, "doc": None, "url": None}
        if c["title"] != title:
            i = self._pick(c["docs"], title)
            if i is None:  # a tab not seen yet, or a page without a title
                c["docs"] = u.documents(hwnd)
                i = self._pick(c["docs"], title)
            if i is None and c["docs"]:
                i = max(range(len(c["docs"])), key=lambda k: _area(u.rect(c["docs"][k])))
            c["doc"] = c["docs"][i] if i is not None else None
            url = u.value(c["doc"]) if c["doc"] is not None else None
            if not _address(url):
                if c["bar"] is None:
                    c["bar"] = u.address_bar(hwnd)
                url = u.value(c["bar"]) if c["bar"] is not None else None
            c["url"], c["title"] = url, title
        return c["url"], (u.rect(c["doc"]) if c["doc"] is not None else None)


_browsers = _BrowserCache()


def page_links(fg: Foreground) -> list | None:
    """The links of the browser tab in front, read now - at the moment of its frame."""
    return _browsers.links(fg.hwnd, fg.title) if fg.process.lower() in BROWSERS else None


def foreground() -> Foreground | None:
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return None
    proc, title = _process_name(hwnd), _title(hwnd)
    url, content = (None, None)
    if proc.lower() in BROWSERS:
        url, content = _browsers.read(int(hwnd), title)
    return Foreground(int(hwnd), proc, title, url, content)


# ---------------------------------------------------------------- a frame of the page content

def grab(fg: Foreground):
    """The page content of the window as a PIL image (in memory), or None if minimised or not drawn."""
    from PIL import Image
    gdi = ctypes.windll.gdi32
    for f, res, args in ((_user32.GetWindowDC, _H, [_H]), (gdi.CreateCompatibleDC, _H, [_H]),
                         (gdi.CreateCompatibleBitmap, _H, [_H, ctypes.c_int, ctypes.c_int]), (gdi.SelectObject, _H, [_H, _H])):
        f.restype, f.argtypes = res, args
    _user32.PrintWindow.argtypes = [_H, _H, ctypes.c_uint]
    _user32.ReleaseDC.argtypes = [_H, _H]
    _user32.IsIconic.argtypes = [_H]
    gdi.GetDIBits.argtypes = [_H, _H, ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
    gdi.DeleteObject.argtypes = [_H]
    gdi.DeleteDC.argtypes = [_H]
    if _user32.IsIconic(_H(fg.hwnd)):
        return None
    r = wintypes.RECT()
    _user32.GetWindowRect(_H(fg.hwnd), ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w < 200 or h < 200:
        return None
    hdc = _user32.GetWindowDC(_H(fg.hwnd))
    mem = gdi.CreateCompatibleDC(hdc)
    bmp = gdi.CreateCompatibleBitmap(hdc, w, h)
    gdi.SelectObject(mem, bmp)
    try:
        _user32.PrintWindow(_H(fg.hwnd), mem, 2)  # PW_RENDERFULLCONTENT

        class BMI(ctypes.Structure):
            _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                        ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                        ("biSizeImage", ctypes.c_uint32), ("x", ctypes.c_int32), ("y", ctypes.c_int32),
                        ("used", ctypes.c_uint32), ("important", ctypes.c_uint32)]
        bmi = BMI(ctypes.sizeof(BMI), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bmi), 0)
        img = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).copy()
    finally:
        gdi.DeleteObject(bmp)
        gdi.DeleteDC(mem)
        _user32.ReleaseDC(_H(fg.hwnd), hdc)
    img = img.crop(content_box((r.left, r.top, r.right, r.bottom), fg.content))
    small = img.convert("L").resize((32, 18))
    if sum(small.getdata()) / (32 * 18) < 3:
        return None  # not drawn (black)
    return img


# ---------------------------------------------------------------- scroll input

class ScrollHook:
    """Low-level mouse wheel and scroll keys (PageDown/Up, Space, arrows, Home/End) in a thread; events() drains
    the times. No admin rights needed (spike 9)."""

    KEYS = {0x21, 0x22, 0x20, 0x26, 0x28, 0x23, 0x24}

    def __init__(self) -> None:
        self._events: deque[float] = deque(maxlen=256)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._tid = None

    def start(self) -> "ScrollHook":
        self._thread.start()
        return self

    def events(self) -> list[float]:
        out = []
        while self._events:
            out.append(self._events.popleft())
        return out

    def _run(self) -> None:
        k32 = ctypes.windll.kernel32
        self._tid = k32.GetCurrentThreadId()
        HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        _user32.CallNextHookEx.argtypes = [_H, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        _user32.CallNextHookEx.restype = ctypes.c_ssize_t
        _user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, _H, wintypes.DWORD]
        _user32.SetWindowsHookExW.restype = _H

        def mouse(n, w, l):
            if n == 0 and w == 0x020A:  # WM_MOUSEWHEEL
                self._events.append(time.monotonic())
            return _user32.CallNextHookEx(None, n, w, l)

        def keys(n, w, l):
            if n == 0 and w == 0x0100:  # WM_KEYDOWN
                vk = ctypes.cast(l, ctypes.POINTER(wintypes.DWORD))[0]
                if vk in self.KEYS:
                    self._events.append(time.monotonic())
            return _user32.CallNextHookEx(None, n, w, l)

        self._procs = (HOOKPROC(mouse), HOOKPROC(keys))  # kept alive
        _user32.SetWindowsHookExW(14, self._procs[0], None, 0)  # WH_MOUSE_LL
        _user32.SetWindowsHookExW(13, self._procs[1], None, 0)  # WH_KEYBOARD_LL
        msg = wintypes.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))

    def stop(self) -> None:
        if self._tid:
            _user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)  # WM_QUIT
