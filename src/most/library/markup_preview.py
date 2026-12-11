"""Preview markup for one section of an existing Library database."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from dataclasses import asdict
from pathlib import Path

import httpx

from most.config import ConfigError, load_config
from most.library.markup import DEFAULT_PROMPT_BYTES, MarkupError, SectionContext, markup_section
from most.models.client import ModelClient, ModelError


def build_section_context(db: sqlite3.Connection, section_id: int,
                          budget: int = DEFAULT_PROMPT_BYTES) -> SectionContext:
    """The section's text from its start, as much as a prompt of `budget` bytes can carry, and titles from the same
    material. The prompt builder cuts the text to what is left after the instructions and the metadata."""
    sections = db.execute(
        "select id, title from section where material_id = "
        "(select material_id from section where id = ?) order by ord, id",
        (section_id,),
    ).fetchall()
    if not sections:
        raise MarkupError(f"Section {section_id} was not found.")

    position = next(i for i, (sid, _) in enumerate(sections) if sid == section_id)
    path = db.execute("select path from section where id = ?", (section_id,)).fetchone()[0] or ""
    title = sections[position][1]
    neighbors = sections[max(0, position - 2):position] + sections[position + 1:position + 3]
    counts = Counter(name for _, name in sections)
    nearest = sorted(range(len(sections)), key=lambda index: abs(index - position))
    allowed = tuple(sections[i][1] for i in nearest if i != position and counts[sections[i][1]] == 1)

    parts, size = [], 0
    for (part,) in db.execute("select text from chunk where section_id = ? and length(trim(text)) > 0 order by id",
                              (section_id,)):
        if size >= budget:  # a character is at least a byte: `budget` characters fill any prompt of `budget` bytes
            break
        part = part.strip()[:budget - size]
        parts.append(part)
        size += len(part) + 2
    text = "\n\n".join(p for p in parts if p)
    if not text:
        raise MarkupError(f"Section {section_id} has no text to mark up.")
    return SectionContext(title, text, tuple(name for _, name in neighbors), allowed, path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Use a public or synthetic test library with a remote setup server.",
    )
    parser.add_argument("--db", type=Path, required=True, help="existing Library SQLite database")
    parser.add_argument("--section", type=int, required=True, help="section ID")
    parser.add_argument("--profile", help="configuration profile with a setup role")
    args = parser.parse_args(argv)
    try:
        uri = args.db.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.execute("begin")
            profile = load_config(profile=args.profile).profile
            setup = profile.roles.get("setup")
            context = build_section_context(db, args.section, setup.prompt_bytes if setup else DEFAULT_PROMPT_BYTES)
        with httpx.Client() as http:
            result = markup_section(ModelClient(profile, http), context)
    except (OSError, sqlite3.Error, ConfigError, ModelError, MarkupError) as exc:
        print(exc, file=sys.stderr)
        return 1
    data = asdict(result)
    if not data.get("dropped_terms"):
        data.pop("dropped_terms", None)  # shown only when the term filter removed something
    print(json.dumps(data, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
