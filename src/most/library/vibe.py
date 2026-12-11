"""The vibe of a subject and how close subjects are (owner, 2026-12-11).

**Vibe = how a subject is studied, not what it is about.** There are no axes and no list of subjects in code: the
setup model reads a subject's material (its books, section titles and a few summaries) and writes, in its own words
and always in English, 2-4 sentences on the kind of thinking the subject asks for, what a student does while studying
it and how heavy the work feels — without naming the subject or its topics (markup.describe_style). The vector of that
description (the embed role, the same query prompt on both sides, so the comparison is symmetric) is the vibe. The
person may rewrite the description in the hub; the model never overwrites it then (vibe_source = 'user').

**Topic = what a subject is about:** the mean of its content sections' vectors (a marked-up section is represented
by its summary, the rest by the mean of its chunks — the same section vectors the graph uses).

**Closeness of two subjects** = vibe_weight · cos(vibes) + (1 − vibe_weight) · cos(topics); vibe_weight comes from
config.toml, [library]. Without a vibe on either side it is the topic alone. The recommender uses the table to suggest
a subject far from the one the person keeps escaping (docs/1-product.md, «Смена предмета», «Застрял»).

The heavy/light label of the subject (subject.vibe) stays as it was.
"""
from __future__ import annotations

import hashlib
import sqlite3

import numpy as np

from most.library.markup import SetupChat, describe_style
from most.models.client import Embedder
from most.store.index import VectorIndex

SECTION_TITLES = 40  # how many section titles of a subject the model sees, spread over its books
SUMMARIES = 6        # how many summaries of marked-up sections it sees, spread the same way
SUMMARY_CHARS = 300


def _spread(items: list, n: int) -> list:
    """`n` items spread evenly from the first to the last (all of them when there are fewer)."""
    if len(items) <= n:
        return items
    return [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)] if n > 1 else items[:1]


def style_context(db: sqlite3.Connection, subject_id: int) -> tuple[str, str]:
    """(name, text) the model describes the subject from: its books, content section titles, a few summaries."""
    name = db.execute("select name from subject where id = ?", (subject_id,)).fetchone()[0]
    books = [r[0] for r in db.execute("select title from material where subject_id = ? order by id", (subject_id,))]
    sections = db.execute(
        "select s.title, s.summary from section s join material m on m.id = s.material_id "
        "where m.subject_id = ? and exists (select 1 from chunk c where c.section_id = s.id) "
        "order by m.id, s.ord, s.id", (subject_id,)).fetchall()
    titles = _spread([t for t, _ in sections], SECTION_TITLES)
    summaries = _spread([s for _, s in sections if s], SUMMARIES)
    text = "Books: " + "; ".join(books) + "\nSections: " + "; ".join(titles)
    if summaries:
        text += "\nSummaries:\n" + "\n".join(f"- {s[:SUMMARY_CHARS]}" for s in summaries)
    return name, text


def vibe_role(roles) -> str:
    """The profile role that writes the vibe: its own "vibe" role when the profile has one (gpt-oss-20b low wrote it
    better than the 27B, scripts/eval_vibe.py, 2026-12-11), else the markup model ("setup")."""
    return "vibe" if "vibe" in roles else "setup"


def generate_vibe(db: sqlite3.Connection, client: SetupChat, subject_id: int, *, force: bool = False,
                  role: str = "setup") -> str | None:
    """Let the model describe how the subject is studied. A description the person wrote stays unless `force` (the
    person asked for the model's one); a subject without text has nothing to describe. Returns the new text or None."""
    source = db.execute("select vibe_source from subject where id = ?", (subject_id,)).fetchone()
    if source is None or (source[0] == "user" and not force):
        return None
    name, text = style_context(db, subject_id)
    if text.endswith("Sections: "):
        return None
    style = describe_style(client, name, text, role=role)
    with db:
        db.execute("update subject set vibe_text = ?, vibe_source = 'model' where id = ?", (style, subject_id))
    return style


def set_vibe_text(db: sqlite3.Connection, subject_id: int, text: str) -> None:
    """The person's description: kept over the model's. An empty one clears it, and the model may write it again."""
    text = " ".join(text.split())
    with db:
        db.execute("update subject set vibe_text = ?, vibe_source = ? where id = ?",
                   (text, "user" if text else "", subject_id))


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def embed_vibes(db: sqlite3.Connection, embedder: Embedder, index: VectorIndex) -> None:
    """Vectors of the subjects' descriptions in this model's index; only new or changed ones are embedded."""
    rows = db.execute("select id, vibe_text from subject where vibe_text != '' order by id").fetchall()
    digests = {sid: _digest(text) for sid, text in rows}
    group = index.load_aligned("vibe_ids", "vibes", "vibe_digests") or {}
    have = {}
    if "vibes" in group and "vibe_digests" in group:
        have = {int(i): (str(d), v) for i, d, v in zip(group["vibe_ids"], group["vibe_digests"], group["vibes"])}
    todo = [(sid, text) for sid, text in rows if have.get(sid, ("",))[0] != digests[sid]]
    if not todo and set(have) == set(digests):
        return
    fresh = dict(zip([sid for sid, _ in todo], embedder.embed_queries([text for _, text in todo]))) if todo else {}
    ids = [sid for sid, _ in rows]
    vecs = [fresh[sid] if sid in fresh else have[sid][1] for sid in ids]
    dim = embedder.dimensions or (len(vecs[0]) if vecs else 1)
    index.save("vibes", np.asarray(vecs, dtype=np.float32).reshape(len(ids), dim))
    index.save("vibe_digests", np.asarray([digests[sid] for sid in ids], dtype="<U16"))
    index.save("vibe_ids", np.asarray(ids, dtype=np.int64))


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 0 else v


def topic_vectors(db: sqlite3.Connection, index: VectorIndex) -> dict[int, np.ndarray]:
    """Per subject: the normalised mean of its content sections' vectors (summary or chunk mean)."""
    group = index.load_aligned("section_ids", "sections") or {}
    if "sections" not in group:
        return {}
    pos = {int(s): i for i, s in enumerate(group["section_ids"])}
    rows = db.execute("select s.id, m.subject_id from section s join material m on m.id = s.material_id "
                      "where exists (select 1 from chunk c where c.section_id = s.id)").fetchall()
    by_subject: dict[int, list[np.ndarray]] = {}
    for sid, subj in rows:
        if sid in pos:
            by_subject.setdefault(subj, []).append(group["sections"][pos[sid]])
    return {subj: _unit(np.mean(vs, axis=0)) for subj, vs in by_subject.items()}


def subject_similarity(db: sqlite3.Connection, index: VectorIndex, vibe_weight: float) -> dict:
    """Subjects and three symmetric tables of closeness (None where a side has no vector): vibe, topic, combined."""
    subjects = [{"id": i, "name": n} for i, n in db.execute("select id, name from subject order by id")]
    group = index.load_aligned("vibe_ids", "vibes") or {}
    vibes = {int(i): _unit(v) for i, v in zip(group.get("vibe_ids", []), group.get("vibes", []))}
    topics = topic_vectors(db, index)

    def table(vectors: dict[int, np.ndarray]) -> list[list[float | None]]:
        return [[float(vectors[a["id"]] @ vectors[b["id"]]) if a["id"] in vectors and b["id"] in vectors
                 else None for b in subjects] for a in subjects]

    vibe, topic = table(vibes), table(topics)

    def mix(v: float | None, t: float | None) -> float | None:
        if v is None or t is None:
            return t if v is None else v
        return vibe_weight * v + (1 - vibe_weight) * t

    combined = [[mix(v, t) for v, t in zip(rv, rt)] for rv, rt in zip(vibe, topic)]
    return {"subjects": subjects, "vibe": vibe, "topic": topic, "combined": combined, "vibe_weight": vibe_weight}
