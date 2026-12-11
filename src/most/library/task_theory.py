"""Use the text of one PDF exercise as a Library search query."""

import json

import pymupdf


def task_query(db, task):
    if task["kind"] != "pdf" or not task["page"] or not task["bbox"]:
        return ""
    try:
        top = pymupdf.Rect(json.loads(task["bbox"])).y0
        siblings = db.execute(
            "select bbox from task where material_id=? and page=? and id!=? and bbox is not null",
            (task["material_id"], task["page"], task["id"]),
        )
        starts = [pymupdf.Rect(json.loads(row["bbox"])).y0 for row in siblings]
        with pymupdf.open(task["path"]) as doc:
            page = doc[task["page"] - 1]
            bottom = min((y for y in starts if y > top), default=page.rect.y1)
            clip = pymupdf.Rect(page.rect.x0, top - 1, page.rect.x1, bottom)
            blocks = [" ".join(block[4].split()) for block in page.get_text("blocks", clip=clip, sort=True)
                      if block[6] == 0 and block[4].strip()]
    except (OSError, RuntimeError, ValueError, TypeError, IndexError):
        return ""
    # The exercise is every block from its heading down to the next exercise: in real sheets the heading
    # («Задание 1: Wait») is a block of its own and the statement follows, so the first block alone is a heading.
    label = " ".join(task["label"].split())
    parts = []
    for i, text in enumerate(blocks):
        if i == 0 and text.lower().startswith(label.lower()):
            text = text[len(label):].lstrip(" .:-–—)")
        if text:
            parts.append(text)
    return " ".join(parts)[:1200].strip()
