"""Synthetic frames through the real Windows OCR and the Probe HTTP endpoint."""
import io
import sys

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

from most.api.app import create_app


pytestmark = [pytest.mark.slow, pytest.mark.skipif(sys.platform != "win32", reason="Windows OCR")]


@pytest.fixture
def probe(data_dir, monkeypatch):
    pytest.importorskip("winocr")
    monkeypatch.setenv("MOST_PROFILE", "fake")
    with TestClient(create_app()) as client:
        yield client


def read_frame(client, size, rows, *, dark=False):
    frame = Image.new("RGB", size, "black" if dark else "white")
    draw = ImageDraw.Draw(frame)
    try:
        font = ImageFont.truetype("arial.ttf", round(32 * size[0] / 1920))
    except OSError:
        pytest.skip("Arial is unavailable")
    boxes = []
    for x, y, text in rows:
        draw.text((x, y), text, font=font, fill="white" if dark else "black")
        boxes.append(draw.textbbox((x, y), text, font=font))
    buffer = io.BytesIO()
    frame.save(buffer, format="PNG")
    response = client.post("/api/probe/screen?ocr_only=true", content=buffer.getvalue(),
                           headers={"Content-Type": "image/png"})
    assert response.status_code == 200
    result = response.json()
    assert result["source"] == "ocr"
    assert (result["width"], result["height"]) == size
    return result["items"], boxes


@pytest.mark.parametrize("size,dark,rows", [
    ((1920, 1080), False, [(130, 270, "How sound waves travel"), (1100, 270, "Five recipes for cold nights")]),
    ((2560, 1440), True, [(990, 690, "How sound waves travel through water")]),
], ids=["two-columns", "dark-downscaled"])
def test_text_and_boxes_in_frame_pixels(probe, size, dark, rows):
    items, boxes = read_frame(probe, size, rows, dark=dark)
    by_text = {item["text_seen"]: item["box"] for item in items}
    assert len(items) == len(rows)
    for (_, _, text), (left, top, right, bottom) in zip(rows, boxes, strict=True):
        box = by_text[text]
        assert abs(box["x"] - left) < 12 and abs(box["y"] - top) < 12
        assert abs(box["x"] + box["w"] - right) < 15 and abs(box["y"] + box["h"] - bottom) < 12


@pytest.mark.parametrize("dark,rows", [
    (False, [(35, 60, "Home"), (35, 120, "Shorts"), (35, 180, "Subscriptions")]),
    (True, []),
], ids=["navigation-only", "blank"])
def test_no_items_on_empty_or_navigation_frame(probe, dark, rows):
    items, _ = read_frame(probe, (1280, 720), rows, dark=dark)
    assert items == []


def test_mixed_alphabets_in_one_caption(probe):
    caption = "Today we study ряды Fourier"
    items, _ = read_frame(probe, (1920, 1080), [(170, 220, caption)], dark=True)
    assert [item["text_seen"] for item in items] == [caption]


@pytest.mark.xfail(strict=True, reason="Bug #33: removing the view count leaves a short title")
def test_short_title_with_view_count(probe):
    items, _ = read_frame(probe, (1280, 720), [(140, 350, "Fourier transform"), (140, 393, "15K views")])
    assert [item["text_seen"] for item in items] == ["Fourier transform"]


@pytest.mark.xfail(strict=True, reason="Bug #34: the counter filter removes educational numbers")
def test_trailing_numbers_in_content(probe):
    caption = "The first primes are 2 3 5 7"
    items, _ = read_frame(probe, (1280, 720), [(120, 220, caption)])
    assert [item["text_seen"] for item in items] == [caption]
