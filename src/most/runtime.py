"""Runtime: config, database, embedder, index, snapshot and engine in one place.

The CLI and the API both build their engine here, so they always agree.

The API serves requests from many threads while an upload runs in another: every thread gets its own SQLite
connection (one connection shared by threads broke under load, docs/bugs.md #11), and a reload swaps the snapshot
and the engine together under a lock.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path

from most.config import Config, EngineParams, load_config
from most.engine.pipeline import Engine
from most.engine.progress import ProgressState
from most.engine.recommend import make_recommender
from most.engine.snapshot import LibrarySnapshot, load_snapshot
from most.models.client import Embedder, make_embedder
from most.store.db import data_dir, open_db
from most.store.index import VectorIndex


@dataclass
class Runtime:
    cfg: Config
    db_path: Path
    embedder: Embedder
    index: VectorIndex
    snapshot: LibrarySnapshot
    engine: Engine
    _local: threading.local = field(default_factory=threading.local, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def open(cls) -> "Runtime":
        cfg = load_config()
        path = data_dir() / "most.db"
        db = open_db(path)
        emb = make_embedder(cfg.profile)
        idx = VectorIndex(data_dir(), emb.model_id, emb.dimensions)
        snap = load_snapshot(db, idx)
        rt = cls(cfg, path, emb, idx, snap, Engine(snap, emb, make_recommender(cfg.recommender, snap), cfg.engine))
        rt._local.db = db
        return rt

    @property
    def db(self) -> sqlite3.Connection:
        """This thread's connection to the database."""
        con = getattr(self._local, "db", None)
        if con is None:
            con = self._local.db = open_db(self.db_path)
        return con

    def reload(self) -> None:
        with self._lock:
            snap = load_snapshot(self.db, self.index)
            self.engine = Engine(snap, self.embedder, make_recommender(self.cfg.recommender, snap), self.engine.params)
            self.snapshot = snap

    def set_params(self, params: EngineParams) -> None:
        with self._lock:
            self.engine = Engine(self.snapshot, self.embedder, make_recommender(self.cfg.recommender, self.snapshot), params)

    # ---- "where am I now" ----
    def picked(self) -> frozenset[int]:
        row = self.db.execute("select value from setting where key = 'active'").fetchone()
        return frozenset(json.loads(row[0])) if row else frozenset()

    def set_picked(self, ids: frozenset[int]) -> None:
        self.db.execute("insert into setting(key, value) values ('active', ?) "
                        "on conflict(key) do update set value = excluded.value", (json.dumps(sorted(ids)),))
        self.db.commit()

    def state(self, picked: frozenset[int] | None = None) -> ProgressState:
        """The person's context from the database: "I'm here" marks, the section read now, recent reading
        and open tasks (most.library.progress)."""
        from most.library.progress import progress_state

        return progress_state(self.db, self.picked() if picked is None else picked)

    def ids_by_title(self, needles: list[str]) -> frozenset[int]:
        out = set()
        for n in needles:
            n = n.lower()
            out |= {int(i) for i, t in zip(self.snapshot.section_ids, self.snapshot.titles) if n in t.lower()}
        return frozenset(out)

    def with_engine_params(self, **kw) -> EngineParams:
        return replace(self.engine.params, **kw)
