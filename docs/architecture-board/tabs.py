"""Tabs shared by every page of the board (gen.py and mk_concepts.py)."""
import os

TABS = [
    ("pipeline.html", "Конвейер"),
    ("index.html", "Архитектура"),
    ("library.html", "Библиотека"),
    ("engine.html", "Движок"),
    ("hub.html", "Хаб и API"),
    ("tests.html", "Тесты"),
]


def nav(current: str) -> str:
    cur = os.path.basename(current)
    links = [f'<a href="{f}"{" class=on" if f == cur else ""}>{t}</a>' for f, t in TABS]
    return '<nav class="nav">' + " · ".join(links) + "</nav>"
