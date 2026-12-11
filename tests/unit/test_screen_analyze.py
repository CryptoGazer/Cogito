"""A whole frame (M4, T4.4): VLM items (or OCR blocks when the VLM fails) -> the engine, item by item."""
import io

import pytest
from PIL import Image

from most.config import EngineParams
from most.engine.pipeline import Engine
from most.engine.progress import ProgressState
from most.engine.recommend.base import ThresholdRecommender
from most.models.client import ModelError
from most.models.fake import FakeEmbedder
from most.screen.analyze import analyze_frame
from most.screen.items import Box, ScreenItem
from most.screen.ocr import Line
from tests.unit.engine_fixtures import LIB, make_snapshot

RSA_TEXT = LIB[1][2][0]
FRAME = Image.new("RGB", (2560, 1440), "white")


def engine():
    return Engine(make_snapshot(), FakeEmbedder(), ThresholdRecommender(), EngineParams())


def rsa_state():
    return ProgressState(picked=frozenset({2}))


class Vlm:
    """A stand-in VLM: remembers what it was sent, answers in the pixels of the image it got."""

    def __init__(self, items=None, fail=False):
        self.items, self.fail, self.seen = items, fail, []

    def __call__(self, image: bytes, width: int, height: int):
        self.seen.append((Image.open(io.BytesIO(image)).format, width, height))
        if self.fail:
            raise ModelError("vlm: timeout")
        return self.items(width, height)


def two_posts(width, height):  # a cat post on the left half, the RSA post on the right half
    return [ScreenItem(text_seen="my cat ignores me again", kind="meme", box=Box(0, 0, width // 2, height // 2)),
            ScreenItem(text_seen=RSA_TEXT, topic="cryptography", kind="video",
                       box=Box(width // 2, 0, width // 2, height // 2))]


def test_vlm_items_go_to_the_engine_and_the_best_one_wins():
    vlm = Vlm(two_posts)
    r = analyze_frame(FRAME, engine(), rsa_state(), vlm=vlm)
    assert r.source == "vlm" and len(r.items) == 2
    assert r.screen.item == 1 and r.screen.decision.action == "show"
    assert r.screen.decision.trace.top[0].title == "RSA Cryptosystem"
    assert set(r.timings) >= {"vlm", "engine"}


def test_the_frame_is_sent_small_and_boxes_come_back_in_frame_pixels():
    vlm = Vlm(two_posts)
    r = analyze_frame(FRAME, engine(), rsa_state(), vlm=vlm, max_side=1280)
    assert vlm.seen == [("JPEG", 1280, 720)]
    assert r.items[1].box == Box(1280, 0, 1280, 720)  # 640 x 360 in the small image, x2


def test_a_failing_vlm_falls_back_to_ocr_blocks():
    lines = [Line("my cat ignores me again", Box(10, 10, 400, 30)), Line(RSA_TEXT[:60], Box(1400, 10, 900, 30)),
             Line(RSA_TEXT[60:], Box(1400, 44, 900, 30))]
    r = analyze_frame(FRAME, engine(), rsa_state(), vlm=Vlm(fail=True), ocr=lambda img: lines)
    assert r.source == "ocr" and "timeout" in r.error
    assert len(r.items) == 2 and r.screen.decision.action == "show" and r.screen.item == 1


def test_without_a_vlm_ocr_is_the_way():
    r = analyze_frame(FRAME, engine(), rsa_state(), vlm=None, ocr=lambda img: [Line(RSA_TEXT, Box(0, 0, 900, 30))])
    assert r.source == "ocr" and r.screen is not None


def test_vlm_boxes_are_tightened_by_ocr_when_it_runs_too():
    lines = [Line(RSA_TEXT, Box(1500, 100, 800, 30))]
    r = analyze_frame(FRAME, engine(), rsa_state(), vlm=Vlm(two_posts), ocr=lambda img: lines)
    assert r.items[1].box == Box(1500, 100, 800, 30)


def test_nothing_seen_is_no_decision():
    r = analyze_frame(FRAME, engine(), rsa_state(), vlm=Vlm(lambda w, h: []), ocr=lambda img: [])
    assert r.items == () and r.screen is None and r.source == "vlm"
    r = analyze_frame(FRAME, engine(), rsa_state(), vlm=Vlm(fail=True), ocr=None)
    assert r.items == () and r.screen is None and r.source == "none" and "timeout" in r.error


def test_cards_from_the_browser_tree_need_neither_vlm_nor_ocr():
    # option 2: the titles come exact from the accessibility tree; the picture is not looked at
    vlm, read = Vlm(two_posts), []
    tree = [ScreenItem(text_seen="my cat ignores me again", kind="video", box=Box(10, 10, 400, 30)),
            ScreenItem(text_seen=RSA_TEXT, kind="video", box=Box(1400, 10, 900, 30))]
    r = analyze_frame(FRAME, engine(), rsa_state(), vlm=vlm, ocr=lambda img: read.append(1) or [], tree=tree)
    assert r.source == "tree" and r.items == tuple(tree)
    assert vlm.seen == [] and read == []
    assert r.screen.item == 1 and r.screen.decision.action == "show"
    assert set(r.timings) == {"engine"}


def test_a_tree_with_no_cards_goes_the_picture_way():
    vlm = Vlm(two_posts)
    r = analyze_frame(FRAME, engine(), rsa_state(), vlm=vlm, tree=[])
    assert r.source == "vlm" and len(vlm.seen) == 1


def test_the_frame_is_never_written_to_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    analyze_frame(FRAME, engine(), rsa_state(), vlm=Vlm(two_posts), ocr=lambda img: [])
    assert list(tmp_path.iterdir()) == []


def test_cli_screen_on_a_picture_file(tmp_path, monkeypatch, capsys):
    import sys
    if sys.platform != "win32":
        pytest.skip("Windows OCR")
    pytest.importorskip("winocr")
    from PIL import ImageDraw, ImageFont
    from most.__main__ import main
    from tests.unit import pdf_factory as pf
    try:
        font = ImageFont.truetype("arial.ttf", 28)
    except OSError:
        pytest.skip("no Arial")
    monkeypatch.setenv("MOST_PROFILE", "fake")
    monkeypatch.setenv("MOST_DATA_DIR", str(tmp_path / "data"))
    assert main(["ingest", str(pf.with_toc(tmp_path / "crypto.pdf")), "--subject", "Crypto"]) == 0
    img = Image.new("RGB", (1600, 400), "white")
    d = ImageDraw.Draw(img)
    d.text((40, 40), "my cat ignores me again", fill="black", font=font)
    d.text((900, 40), "RSA public key cryptography", fill="black", font=font)
    shot = tmp_path / "shot.png"
    img.save(shot)
    capsys.readouterr()
    assert main(["screen", str(shot)]) == 0
    out = capsys.readouterr().out
    assert "source: ocr" in out and "RSA public key cryptography" in out and "my cat ignores me again" in out
