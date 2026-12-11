"""Probe with a screenshot (M4, T4.5): the picture comes as the raw request body and stays in memory."""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from most.screen.items import Box, ScreenItem
from most.screen.ocr import Line
from tests.unit import pdf_factory as pf
from tests.unit.test_api import upload

RSA = "RSA public key cryptography: the modulus is the product of two primes"


def png(w=1600, h=900) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def client(data_dir, monkeypatch, tmp_path):
    monkeypatch.setenv("MOST_PROFILE", "fake")
    from most.api.app import create_app
    app = create_app()
    with TestClient(app) as c:
        c.app_state = app.state
        upload(c, pf.with_toc(tmp_path / "crypto.pdf"))
        yield c


def post(c, body, **params):
    return c.post("/api/probe/screen", content=body, params=params, headers={"content-type": "image/png"})


def test_ocr_items_with_boxes_and_the_decision(client):
    client.app_state.screen_vlm = None
    client.app_state.screen_ocr = lambda img: [Line("my cat ignores me again", Box(10, 10, 400, 30)),
                                               Line(RSA, Box(900, 10, 650, 30))]
    r = post(client, png())
    assert r.status_code == 200
    j = r.json()
    assert (j["source"], j["width"], j["height"]) == ("ocr", 1600, 900)
    assert [i["text_seen"] for i in j["items"]] == ["my cat ignores me again", RSA]
    assert j["items"][1]["box"] == {"x": 900, "y": 10, "w": 650, "h": 30}
    assert all("decision" in i for i in j["items"])
    assert j["item"] in (0, 1) and j["decision"]["action"] in ("show", "wait")


def test_vlm_items_come_back_in_frame_pixels(client):
    seen = []

    def vlm(data, w, h):
        seen.append((w, h))
        return [ScreenItem(text_seen=RSA, topic="cryptography", kind="video", box=Box(0, 0, w // 2, h // 2))]
    client.app_state.screen_vlm = vlm
    client.app_state.screen_ocr = None
    j = post(client, png(2560, 1440)).json()
    assert j["source"] == "vlm" and seen == [(1280, 720)]
    assert j["items"][0]["box"] == {"x": 0, "y": 0, "w": 1280, "h": 720}
    assert j["items"][0]["topic"] == "cryptography" and j["items"][0]["kind"] == "video"


def test_no_eyes_on_this_machine_is_said_plainly(client):
    client.app_state.screen_vlm = None
    client.app_state.screen_ocr = None
    j = post(client, png()).json()
    assert j["source"] == "none" and j["items"] == [] and j["decision"] is None and "OCR" in j["error"]


@pytest.mark.parametrize("body", [b"", b"not a picture"])
def test_not_a_picture_is_422(client, body):
    client.app_state.screen_ocr = lambda img: []
    assert post(client, body).status_code == 422


def test_ocr_only_skips_the_vlm(client):
    client.app_state.screen_vlm = lambda data, w, h: pytest.fail("the VLM must not be called")
    client.app_state.screen_ocr = lambda img: [Line(RSA, Box(0, 0, 600, 30))]
    assert post(client, png(), ocr_only="true").json()["source"] == "ocr"


def huge_header_png(w=20000, h=20000) -> bytes:
    """A tiny PNG whose header claims a giant picture (a decompression bomb, docs/bugs.md #39)."""
    import struct, zlib
    raw = png(1, 1)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    chunk = b"IHDR" + ihdr
    return raw[:8] + struct.pack(">I", 13) + chunk + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF) + raw[33:]


@pytest.mark.parametrize("size", [(20000, 20000), (9000, 9000)])
def test_a_giant_picture_is_refused_not_a_crash(client, size):
    client.app_state.screen_ocr = lambda img: pytest.fail("a giant picture must not be read")
    r = post(client, huge_header_png(*size))
    assert r.status_code == 413
