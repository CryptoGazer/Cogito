"""The library in memory, as the engine sees it. Built once per library change."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import numpy as np

from most.library.terms import Dictionary
from most.store.index import LOCK, VectorIndex


@dataclass(frozen=True)
class LibrarySnapshot:
    section_ids: np.ndarray        # (S,) db ids, index order
    titles: tuple[str, ...]
    order: np.ndarray              # (S,) position inside its material
    material_ids: np.ndarray       # (S,)
    closed: np.ndarray             # (S,) bool
    chunk_embs: np.ndarray         # (C, d) unit vectors
    chunk_section_idx: np.ndarray  # (C,) section index (not id)
    chunk_ids: np.ndarray          # (C,)
    chunk_pages: np.ndarray        # (C,)
    mu: np.ndarray                 # (S,) background mean
    sigma: np.ndarray              # (S,) background spread
    edges: tuple                   # ((a_idx, b_idx, weight), ...)
    dictionary: Dictionary

    @property
    def n(self) -> int:
        return len(self.section_ids)


def _closed(section) -> bool:
    """No hook to it: the person marked it done, or the markup model found it only introduces or lists what other
    sections explain (docs/bugs.md #72) and the person did not say it is content. Search still finds both."""
    return section["status"] == "done" or (bool(section["overview"]) and section["kind"] != "content")


def load_snapshot(db: sqlite3.Connection, index: VectorIndex) -> LibrarySnapshot:
    with LOCK:
        if not index.exists("section_ids"):
            return LibrarySnapshot(np.zeros(0, np.int64), (), np.zeros(0, np.int64), np.zeros(0, np.int64),
                                   np.zeros(0, bool), np.zeros((0, 1), np.float32), np.zeros(0, np.int64),
                                   np.zeros(0, np.int64), np.zeros(0, np.int64), np.zeros(0, np.float32),
                                   np.ones(0, np.float32), (), Dictionary.build([], 0))
        # The index may be one step behind or ahead of the database (an ingest stopped between embed_missing and
        # rebuild_library, a material deleted before the rebuild): keep only what both sides know.
        info = {r["id"]: r for r in db.execute("select id, title, ord, material_id, status, overview, kind from section")}
        # A write stopped between two files leaves ids and rows of different lengths (docs/bugs.md #44): such a group
        # cannot be matched to its ids, so it counts as absent until the next refresh rebuilds it. Without background
        # (sigma = inf) z is 0: no hook from this library until then, but no crash either.
        sec_group = index.load_aligned("section_ids", "bg_mu", "bg_sigma")
        all_secs = index.load("section_ids")
        if sec_group is None or "bg_mu" not in sec_group or "bg_sigma" not in sec_group:
            mu_all, sigma_all = np.zeros(len(all_secs), np.float32), np.full(len(all_secs), np.inf, np.float32)
        else:
            mu_all, sigma_all = sec_group["bg_mu"], sec_group["bg_sigma"]
        keep_sec = np.asarray([int(s) in info for s in all_secs], dtype=bool)
        sec_ids = all_secs[keep_sec]
        pos = {int(s): i for i, s in enumerate(sec_ids)}
        titles = tuple(info[int(s)]["title"] for s in sec_ids)
        crow = {r[0]: (r[1], r[2]) for r in db.execute("select id, section_id, page from chunk")}
        chunk_group = index.load_aligned("chunk_ids", "chunks") or {}
        all_chunks = chunk_group.get("chunk_ids", np.zeros(0, np.int64))
        keep_chunk = np.asarray([int(c) in crow and crow[int(c)][0] in pos for c in all_chunks], dtype=bool)
        chunk_ids = all_chunks[keep_chunk]
        chunk_embs = chunk_group["chunks"][keep_chunk] if "chunks" in chunk_group else \
            np.zeros((0, index.dimensions or 1), np.float32)
        edges = tuple((pos[a], pos[b], w) for a, b, w in db.execute("select a, b, weight from edge_sim")
                      if a in pos and b in pos)
        # a section without chunks (service, or not cut yet) is never matched by its terms (docs/bugs.md #42)
        with_text = {crow[int(c)][0] for c in chunk_ids}
        # a weight the person set by hand is the weight the engine uses, 0 included (docs/bugs.md #49)
        terms = [(r[0], r[1], r[2]) for r in db.execute(
                     "select term, section_id, case when source = 'user' then weight end from term")
                 if r[1] in pos and r[1] in with_text]
        return LibrarySnapshot(
            section_ids=sec_ids,
            titles=titles,
            order=np.asarray([info[int(s)]["ord"] for s in sec_ids], dtype=np.int64),
            material_ids=np.asarray([info[int(s)]["material_id"] for s in sec_ids], dtype=np.int64),
            closed=np.asarray([_closed(info[int(s)]) for s in sec_ids], dtype=bool),
            chunk_embs=chunk_embs,
            chunk_section_idx=np.asarray([pos[crow[int(c)][0]] for c in chunk_ids], dtype=np.int64),
            chunk_ids=chunk_ids,
            chunk_pages=np.asarray([crow[int(c)][1] for c in chunk_ids], dtype=np.int64),
            mu=mu_all[keep_sec],
            sigma=sigma_all[keep_sec],
            edges=edges,
            dictionary=Dictionary.build(terms, n_sections=len(sec_ids)),
        )
