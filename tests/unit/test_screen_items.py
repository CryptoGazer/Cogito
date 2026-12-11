"""Screen items (M4, T4.1): what the VLM sees on one screenshot, one item per post / video card / message."""
import json

import pytest

from most.engine.types import Post
from most.screen.items import Box, ItemsError, ScreenItem, parse_items

W, H = 1920, 1080
ONE = {"topic": "cryptography", "text_seen": "RSA explained in 5 minutes", "formulas": ["c = m^e mod n"],
       "is_educational": True, "kind": "video", "box": {"x": 100, "y": 200, "w": 400, "h": 300}}


def test_a_plain_items_object():
    items = parse_items(json.dumps({"items": [ONE]}), W, H)
    assert items == [ScreenItem(topic="cryptography", text_seen="RSA explained in 5 minutes", formulas=("c = m^e mod n",),
                                is_educational=True, kind="video", box=Box(100, 200, 400, 300))]


@pytest.mark.parametrize("raw", [
    json.dumps([ONE]),                                        # a bare list
    "```json\n" + json.dumps({"items": [ONE]}) + "\n```",     # in a fence
    "Here is what I see:\n" + json.dumps({"items": [ONE]}),   # words before the object
])
def test_other_shapes_of_the_same_answer(raw):
    assert parse_items(raw, W, H)[0].text_seen == "RSA explained in 5 minutes"


def test_a_box_is_clipped_to_the_screenshot():
    item = {**ONE, "box": {"x": 1800, "y": -50, "w": 400, "h": 200}}  # runs off the right edge and the top
    assert parse_items(json.dumps({"items": [item]}), W, H)[0].box == Box(1800, 0, 120, 150)


def test_a_box_as_a_list_and_a_missing_box():
    a = {**ONE, "box": [10, 20, 30, 40]}
    b = {k: v for k, v in ONE.items() if k != "box"}
    got = parse_items(json.dumps({"items": [a, b]}), W, H)
    assert got[0].box == Box(10, 20, 30, 40) and got[1].box is None


def test_items_without_any_text_are_dropped():
    empty = {"topic": " ", "text_seen": "", "formulas": [], "kind": "ad"}
    assert parse_items(json.dumps({"items": [empty, ONE]}), W, H) == parse_items(json.dumps({"items": [ONE]}), W, H)


def test_loose_fields_are_brought_to_the_schema():
    item = {"topic": None, "text_seen": "  Fourier   series\nintro ", "formulas": "a_n cos(nx)", "kind": "Meme",
            "is_educational": "yes"}
    got = parse_items(json.dumps({"items": [item]}), W, H)[0]
    assert (got.topic, got.text_seen, got.formulas, got.kind, got.is_educational) == \
        ("", "Fourier series intro", ("a_n cos(nx)",), "meme", True)
    odd = parse_items(json.dumps({"items": [{"text_seen": "x y", "kind": "banner"}]}), W, H)[0]
    assert odd.kind == "other"


def test_an_empty_screen_is_no_items():
    assert parse_items('{"items": []}', W, H) == []


@pytest.mark.parametrize("raw", ["", "I cannot see the image.", '{"posts": 3}', '{"items": "none"}', "[1, 2]"])
def test_not_the_schema_is_an_error(raw):
    with pytest.raises(ItemsError):
        parse_items(raw, W, H)


def test_an_item_becomes_a_post_for_the_engine():
    item = parse_items(json.dumps({"items": [ONE]}), W, H)[0]
    assert item.to_post(dwell_s=2.5, ts=10.0) == Post("RSA explained in 5 minutes", topic="cryptography",
                                                     formulas=("c = m^e mod n",), kind="video", source="vlm",
                                                     dwell_s=2.5, ts=10.0)


def test_box_area_and_overlap():
    a, b = Box(0, 0, 100, 100), Box(50, 50, 100, 100)
    assert a.area == 10_000 and a.iou(b) == pytest.approx(2500 / 17500) and a.iou(a) == 1.0
    assert Box(0, 0, 10, 10).iou(Box(20, 20, 5, 5)) == 0.0


# ---------- review, bug #38 ----------

def test_clean_json_with_a_code_fence_inside_a_caption():
    item = {**ONE, "text_seen": "print('hi') ```python\nx = 1\n``` neat"}
    got = parse_items(json.dumps({"items": [item]}), W, H)
    assert got[0].text_seen.startswith("print('hi')")


@pytest.mark.parametrize("box", ['{"x": NaN, "y": 0, "w": 10, "h": 10}', '{"x": -1e400, "y": 0, "w": 1e400, "h": 10}'])
def test_a_box_that_is_not_finite_is_no_box(box):
    raw = '{"items": [{"text_seen": "Fourier series", "box": %s}]}' % box
    assert parse_items(raw, W, H)[0].box is None


def test_items_without_any_known_text_field_are_an_error():
    with pytest.raises(ItemsError):
        parse_items(json.dumps({"items": [{"text": "Fourier series", "kind": "video"}]}), W, H)


def test_bbox_2d_is_qwen3_vl_corners_from_0_to_1000():
    """Qwen3-VL gives a box as [x1, y1, x2, y2], each from 0 to 1000 of the picture (docs/bugs.md #61)."""
    item = {"text_seen": "Carnot cycle explained", "bbox_2d": [100, 200, 300, 400]}
    assert parse_items(json.dumps({"items": [item]}), 1280, 619)[0].box == Box(128, 124, 256, 124)


def test_bbox_2d_running_off_the_edge_is_clipped():
    item = {"text_seen": "A card at the right edge", "bbox_2d": [885, 488, 1010, 888]}
    assert parse_items(json.dumps({"items": [item]}), 1000, 500)[0].box == Box(885, 244, 115, 200)
