"""VLM call (M4, T4.2): the screenshot goes to the `vlm` role of the profile; the answer becomes screen items."""
import base64
import json

import httpx
import pytest

from most.config import Profile, RoleCfg
from most.models.client import ModelClient, ModelError
from most.screen.items import Box
from most.screen.vlm import describe_screen

PNG = b"\x89PNG\r\n\x1a\nfake-image-bytes"
GOOD = json.dumps({"items": [{"topic": "physics", "text_seen": "Carnot cycle explained", "kind": "video",
                              "box": {"x": 0, "y": 0, "w": 300, "h": 200}}]})


def client(answers, calls):
    def handler(request: httpx.Request):
        body = json.loads(request.content)
        calls.append(body)
        content = answers[min(len(calls) - 1, len(answers) - 1)]
        if isinstance(content, int):
            return httpx.Response(content, text="boom")
        return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}]})
    prof = Profile(name="t", base_url="http://srv/v1", api_key="k", roles={"vlm": RoleCfg(model="qwen3-vl-8b", timeout_s=5)})
    return ModelClient(prof, http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_the_screenshot_goes_to_the_vlm_and_items_come_back():
    calls = []
    items = describe_screen(client([GOOD], calls), PNG, 1280, 720)
    assert [i.text_seen for i in items] == ["Carnot cycle explained"]
    req = calls[0]
    assert req["model"] == "qwen3-vl-8b"
    parts = req["messages"][-1]["content"]
    text = next(p["text"] for p in parts if p["type"] == "text")
    url = next(p["image_url"]["url"] for p in parts if p["type"] == "image_url")
    assert url == "data:image/png;base64," + base64.b64encode(PNG).decode()
    assert "items" in text and "bbox_2d" in text


def test_jpeg_is_sent_as_jpeg():
    calls = []
    describe_screen(client([GOOD], calls), b"\xff\xd8\xffjpeg", 10, 10)
    url = next(p["image_url"]["url"] for p in calls[0]["messages"][-1]["content"] if p["type"] == "image_url")
    assert url.startswith("data:image/jpeg;base64,")


def test_a_broken_answer_is_asked_again_once_with_the_error():
    calls = []
    items = describe_screen(client(["I see a video about physics.", GOOD], calls), PNG, 1280, 720)
    assert len(calls) == 2 and items[0].topic == "physics"
    again = calls[1]["messages"]
    assert again[-2]["role"] == "assistant" and again[-2]["content"] == "I see a video about physics."
    assert "JSON" in again[-1]["content"]


def test_two_broken_answers_are_a_model_error():
    with pytest.raises(ModelError, match="vlm"):
        describe_screen(client(["no", "still no"], []), PNG, 1280, 720)


def test_a_server_failure_is_a_model_error():
    with pytest.raises(ModelError):
        describe_screen(client([503], []), PNG, 1280, 720)


def _prompt(calls):
    return next(p["text"] for p in calls[0]["messages"][-1]["content"] if p["type"] == "text")


def test_the_prompt_asks_for_qwen3_vl_boxes_and_a_short_answer():
    """Short answer (VLM basket 2026-12-11: 11.6 s -> 5.5 s on a 10-card grid): text and box only, no fields the engine never reads."""
    calls = []
    describe_screen(client([GOOD], calls), PNG, 1280, 720)
    text = _prompt(calls)
    assert "bbox_2d" in text and "0 to 1000" in text
    assert "is_educational" not in text and '"kind"' not in text


def test_boxes_come_back_in_pixels_of_the_screenshot():
    answer = json.dumps({"items": [{"text_seen": "Carnot cycle explained", "bbox_2d": [0, 0, 500, 500]}]})
    assert describe_screen(client([answer], []), PNG, 1280, 720)[0].box == Box(0, 0, 640, 360)
