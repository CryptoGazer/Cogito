"""The VLM reads a screenshot into screen items (docs/3-architecture.md, section 4; M4, T4.2).

One call per frame on the `vlm` role of the profile (OpenAI-compatible chat with an image). A broken answer is
asked again once, with the error; a second one is a ModelError, and the frame goes the OCR way.
"""
from __future__ import annotations

import base64

from most.models.client import ModelClient, ModelError
from most.screen.items import ItemsError, ScreenItem, parse_items

# Short answer (VLM basket 2026-12-11, docs/test-results.md): text and box only - 8B on a 10-card grid 11.6 s -> 5.5 s,
# 6 -> 9 cards found. Boxes in Qwen3-VL's own form: corners from 0 to 1000 of the picture (docs/bugs.md #61).
PROMPT = """This is a screenshot of a social feed, a video site or a messenger.
List every post, video card or message, including ones cut off by the edge. One item per post or card: its title,
caption or message text as written, in its own language. Not the text drawn on its picture or thumbnail, not the
channel name, views or date. Ignore the app's own buttons, menus, section headers, filter chips and side-bar ads.

Answer with compact JSON on one line, no spaces:
{"items":[{"text_seen":"...","bbox_2d":[x1,y1,x2,y2]}]}
bbox_2d is the whole post or card (picture and text), in coordinates from 0 to 1000 relative to the screenshot.
Add "formulas":["LaTeX"] only to an item that shows a formula, and "topic":"a few words" only to an item with no
readable text. If nothing is visible: {"items":[]}"""

AGAIN = "That answer could not be used ({error}). Answer again with the JSON object only, nothing else."


def _mime(image: bytes) -> str:
    if image[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if image[:4] == b"RIFF" and image[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


def describe_screen(client: ModelClient, image: bytes, width: int, height: int, retries: int = 1) -> list[ScreenItem]:
    """Screen items of one screenshot (`image` as PNG/JPEG bytes of `width` x `height` pixels)."""
    url = f"data:{_mime(image)};base64,{base64.b64encode(image).decode()}"
    messages: list[dict] = [{"role": "user", "content": [
        {"type": "text", "text": PROMPT},
        {"type": "image_url", "image_url": {"url": url}},
    ]}]
    for attempt in range(retries + 1):
        answer = client.chat("vlm", messages, temperature=0)
        try:
            return parse_items(answer, width, height)
        except ItemsError as e:
            if attempt == retries:
                raise ModelError(f"vlm: no screen items after {retries + 1} answers: {e}") from e
            messages = [*messages, {"role": "assistant", "content": answer},
                        {"role": "user", "content": AGAIN.format(error=e)}]
    raise AssertionError("unreachable")
