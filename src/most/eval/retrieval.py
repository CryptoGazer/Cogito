"""Model-level retrieval evaluation for the Library embedding role.

Unlike engine evaluation, this measures only query-to-document embeddings: recall, reciprocal rank,
latency and explicitly named hard negatives. It therefore stays useful while engine thresholds change.
"""
from __future__ import annotations

import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from most.models.client import Embedder, ModelError


@dataclass(frozen=True)
class RetrievalDocument:
    id: str
    title: str
    text: str
    subject: str = ""
    material: str = ""


@dataclass(frozen=True)
class RetrievalCase:
    id: str
    query: str
    expect: tuple[str, ...]
    avoid: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class RetrievalResult:
    case: RetrievalCase
    rank: int | None
    top: tuple[tuple[str, float], ...]


@dataclass
class RetrievalReport:
    results: list[RetrievalResult]
    recall1: float
    recall3: float
    mrr: float
    trap_top3_rate: float
    index_seconds: float
    query_p50_ms: float
    query_p95_ms: float
    by_tag: dict[str, float] = field(default_factory=dict)


def _strings(value, field_name: str, case_id: str) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list) and all(isinstance(x, str) for x in value):
        return tuple(value)
    raise ValueError(f"case {case_id}: {field_name} must be a string or list of strings")


def load_retrieval_set(path: Path) -> tuple[list[RetrievalDocument], list[RetrievalCase]]:
    raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    documents = [RetrievalDocument(id=d["id"], title=d["title"], text=d["text"],
                                   subject=d.get("subject", ""), material=d.get("material", ""))
                 for d in raw.get("document", [])]
    ids = [d.id for d in documents]
    if len(set(ids)) != len(ids):
        raise ValueError("retrieval document ids must be unique")
    known = set(ids)
    cases = []
    for c in raw.get("case", []):
        expect = _strings(c.get("expect", []), "expect", c.get("id", "?"))
        avoid = _strings(c.get("avoid", []), "avoid", c.get("id", "?"))
        unknown = (set(expect) | set(avoid)) - known
        if not expect or unknown:
            raise ValueError(f"case {c.get('id')}: expected ids must exist; unknown={sorted(unknown)}")
        cases.append(RetrievalCase(id=c["id"], query=c["query"], expect=expect, avoid=avoid,
                                   tags=tuple(c.get("tags", ()))))
    if not documents or not cases:
        raise ValueError("retrieval set needs at least one document and one case")
    return documents, cases


def _rate(values: list[bool]) -> float:
    return sum(values) / len(values) if values else 0.0


def run_retrieval(documents: list[RetrievalDocument], cases: list[RetrievalCase],
                  embedder: Embedder) -> RetrievalReport:
    started = time.perf_counter()
    doc_vectors = np.asarray(embedder.embed_docs(
        [d.text for d in documents], [d.title for d in documents],
        subjects=[d.subject for d in documents], materials=[d.material for d in documents]
    ), dtype=np.float32)
    index_seconds = time.perf_counter() - started
    if doc_vectors.ndim != 2 or doc_vectors.shape[0] != len(documents):
        raise ModelError(f"embed: document matrix has invalid shape {doc_vectors.shape}")

    results: list[RetrievalResult] = []
    latencies = []
    for case in cases:
        t0 = time.perf_counter()
        query = np.asarray(embedder.embed_query(case.query), dtype=np.float32)
        latencies.append((time.perf_counter() - t0) * 1000)
        if query.ndim != 1 or query.shape[0] != doc_vectors.shape[1]:
            raise ModelError(f"embed: query dimension {query.shape} does not match documents {doc_vectors.shape[1]}")
        scores = doc_vectors @ query
        order = np.argsort(-scores, kind="stable")
        rank = next((i + 1 for i, row in enumerate(order) if documents[int(row)].id in case.expect), None)
        top = tuple((documents[int(row)].id, float(scores[int(row)])) for row in order[:5])
        results.append(RetrievalResult(case, rank, top))

    recall1 = _rate([r.rank == 1 for r in results])
    recall3 = _rate([r.rank is not None and r.rank <= 3 for r in results])
    mrr = float(np.mean([1.0 / r.rank if r.rank else 0.0 for r in results]))
    traps = [r for r in results if r.case.avoid]
    trap_rate = _rate([bool(set(r.case.avoid) & {doc_id for doc_id, _ in r.top[:3]}) for r in traps])
    tags = sorted({tag for r in results for tag in r.case.tags})
    by_tag = {tag: _rate([r.rank is not None and r.rank <= 3 for r in results if tag in r.case.tags])
              for tag in tags}
    return RetrievalReport(results, recall1, recall3, mrr, trap_rate, index_seconds,
                           float(np.percentile(latencies, 50)), float(np.percentile(latencies, 95)), by_tag)


def load_library_cases(path: Path, titles: tuple[str, ...]) -> list[RetrievalCase]:
    """Cases whose `expect`/`avoid` are section titles of an ingested library (any one is a hit)."""
    raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    known, cases = set(titles), []
    for c in raw.get("case", []):
        expect = _strings(c.get("expect", []), "expect", c.get("id", "?"))
        avoid = _strings(c.get("avoid", []), "avoid", c.get("id", "?"))
        unknown = (set(expect) | set(avoid)) - known
        if not expect or unknown:
            raise ValueError(f"case {c.get('id')}: expected titles must be library sections; unknown={sorted(unknown)}")
        cases.append(RetrievalCase(id=c["id"], query=c["query"], expect=expect, avoid=avoid,
                                   tags=tuple(c.get("tags", ()))))
    if not cases:
        raise ValueError("library retrieval set needs at least one case")
    return cases


def run_library_retrieval(cases: list[RetrievalCase], snap, embedder: Embedder,
                          k_chunks: int = 60) -> RetrievalReport:
    """Search the whole library like the hub does; a section ranks by its best chunk."""
    from most.library.search import search_chunks

    results, latencies = [], []
    for case in cases:
        t0 = time.perf_counter()
        hits = search_chunks(case.query, snap, embedder, k=k_chunks)
        latencies.append((time.perf_counter() - t0) * 1000)
        ranked: list[tuple[str, float]] = []
        seen: set[int] = set()
        for h in hits:
            sec = int(snap.chunk_section_idx[h.index])
            if sec not in seen:
                seen.add(sec)
                ranked.append((snap.titles[sec], float(h.score)))
        rank = next((i + 1 for i, (title, _) in enumerate(ranked) if title in case.expect), None)
        results.append(RetrievalResult(case, rank, tuple(ranked[:5])))

    traps = [r for r in results if r.case.avoid]
    tags = sorted({tag for r in results for tag in r.case.tags})
    return RetrievalReport(
        results,
        _rate([r.rank == 1 for r in results]),
        _rate([r.rank is not None and r.rank <= 3 for r in results]),
        float(np.mean([1.0 / r.rank if r.rank else 0.0 for r in results])),
        _rate([bool(set(r.case.avoid) & {t for t, _ in r.top[:3]}) for r in traps]),
        0.0,
        float(np.percentile(latencies, 50)), float(np.percentile(latencies, 95)),
        {tag: _rate([r.rank is not None and r.rank <= 3 for r in results if tag in r.case.tags]) for tag in tags},
    )
