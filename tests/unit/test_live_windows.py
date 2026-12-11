"""Windows glue of the live loop (M4, T4.6): the pure parts; the rest is checked by a live run."""
import sys

import pytest

from most.live.windows import content_box


def test_the_content_rect_becomes_a_box_inside_the_window_picture():
    # Firefox window at (-8,-8)-(1928,1160) (maximised), page content (0,112)-(1920,1152) on screen
    assert content_box((-8, -8, 1928, 1160), (0, 112, 1920, 1152)) == (8, 120, 1928, 1160)


def test_content_outside_the_window_is_clipped():
    assert content_box((100, 100, 900, 700), (50, 150, 1000, 800)) == (0, 50, 800, 600)


def test_no_content_rect_means_the_whole_window():
    assert content_box((0, 0, 800, 600), None) == (0, 0, 800, 600)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows")
def test_the_foreground_window_is_read_without_error():
    from most.live.windows import foreground
    fg = foreground()
    assert fg is None or (fg.hwnd and isinstance(fg.process, str))
