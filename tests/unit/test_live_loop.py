"""The live loop on fakes (M4, T4.6): the foreground window, input events and a clock come from outside; frames
are taken only for a known feed in front, analysed one at a time, and dropped at once when work comes to front."""
from most.live.loop import Foreground, Loop

YT = Foreground(hwnd=1, process="firefox.exe", title="YouTube — Mozilla Firefox", url="www.youtube.com/",
                content=(0, 112, 1920, 1152))
YT_VIDEO = Foreground(hwnd=1, process="firefox.exe", title="Carnot - YouTube", url="www.youtube.com/watch?v=x",
                      content=(0, 112, 1920, 1152))
CODE = Foreground(hwnd=2, process="Code.exe", title="main.py - Visual Studio Code", url=None, content=None)
MAIL = Foreground(hwnd=3, process="firefox.exe", title="Inbox", url="mail.google.com/mail/u/0/", content=(0, 112, 1920, 1152))


class World:
    def __init__(self, fg):
        self.fg, self.now, self.grabs, self.seen = fg, 0.0, [], []

    def where(self):
        return self.fg

    def grab(self, fg):
        self.grabs.append((self.now, fg.hwnd, fg.content))
        return f"frame@{self.now:.1f}"

    def analyze(self, frame, screen):
        self.seen.append((frame, screen.app, screen.kind))
        return "decision"


def loop(world):
    return Loop(where=world.where, grab=world.grab, analyze=world.analyze, clock=lambda: world.now)


def run(world, lp, until, step=0.1):
    while world.now < until - 1e-9:
        world.now = round(world.now + step, 3)
        lp.tick()


def test_grid_frame_after_scroll_and_quiet_is_analysed():
    w = World(YT)
    lp = loop(w)
    lp.tick()
    w.now = 1.0
    lp.scrolled()
    run(w, lp, 2.5)
    assert [t for t, _, _ in w.grabs] == [2.0]
    assert w.seen == [("frame@2.0", "youtube", "grid")]


def test_the_frame_is_the_page_content_only():
    w = World(YT)
    lp = loop(w)
    lp.tick(); lp.scrolled()
    run(w, lp, 1.5)
    assert w.grabs[0][2] == (0, 112, 1920, 1152)


def test_work_in_front_takes_no_frame_and_drops_the_waiting_one():
    w = World(YT)
    lp = loop(w)
    lp.analyze_now = False            # the eyes are busy: the frame waits
    lp.tick(); lp.scrolled()
    run(w, lp, 1.5)
    assert len(w.grabs) == 1 and lp.waiting
    w.fg = CODE
    lp.tick()
    assert not lp.waiting             # dropped at once
    lp.analyze_now = True
    lp.scrolled()
    run(w, lp, 5.0)
    assert len(w.grabs) == 1 and w.seen == []


def test_other_sites_are_not_looked_at():
    w = World(MAIL)
    lp = loop(w)
    lp.tick(); lp.scrolled()
    run(w, lp, 5.0)
    assert w.grabs == [] and w.seen == []


def test_a_video_is_looked_at_after_two_seconds_and_then_every_twelve():
    w = World(YT_VIDEO)
    lp = loop(w)
    lp.tick()
    run(w, lp, 27.0, step=0.5)
    assert [t for t, _, _ in w.grabs] == [2.0, 14.0, 26.0]
    assert {k for _, _, k in w.seen} == {"video"}


def test_while_the_eyes_are_busy_the_frame_looked_at_longer_waits():
    w = World(YT)
    lp = loop(w)
    lp.analyze_now = False
    lp.tick()
    lp.scrolled(); run(w, lp, 1.1)        # frame A at 1.0
    w.now = 5.0; lp.scrolled()            # looked at A for ~3.9 s
    run(w, lp, 6.1)                       # frame B at 6.0
    w.now = 6.5; lp.scrolled()            # looked at B for 0.4 s
    assert lp.waiting == "frame@1.0"


def test_a_minimised_or_black_window_gives_no_frame():
    w = World(YT)
    w.grab = lambda fg: None
    lp = loop(w)
    lp.tick(); lp.scrolled()
    run(w, lp, 2.0)
    assert w.seen == [] and not lp.waiting


def test_each_change_of_screen_is_reported_once():
    w = World(YT)
    changes = []
    lp = Loop(where=w.where, grab=w.grab, analyze=w.analyze, clock=lambda: w.now, on_screen=lambda s: changes.append(s.mode))
    lp.tick(); lp.tick()
    w.fg = CODE
    lp.tick(); lp.tick()
    w.fg = YT
    lp.tick()
    assert changes == ["feed", "work", "feed"]
