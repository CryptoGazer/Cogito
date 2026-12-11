"""Weights of active sections — the person's context (docs/3-architecture.md, section 4).

A hook may lean on a weak link to what the person studies now, never on a weak link to a
random chapter. All ids here are section db ids.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from most.config import EngineParams
from most.engine.snapshot import LibrarySnapshot


@dataclass(frozen=True)
class ProgressState:
    current: int | None = None
    picked: frozenset[int] = field(default_factory=frozenset)
    todo_task_sections: frozenset[int] = field(default_factory=frozenset)
    recent: frozenset[int] = field(default_factory=frozenset)


def active_weights(snap: LibrarySnapshot, state: ProgressState, params: EngineParams) -> np.ndarray:
    pos = {int(s): i for i, s in enumerate(snap.section_ids)}
    known = lambda ids: {pos[i] for i in ids if i in pos}  # noqa: E731
    cur = pos.get(state.current) if state.current is not None else None
    active = known(state.picked) | known(state.todo_task_sections)
    recent = known(state.recent)

    w = np.full(snap.n, params.w_min, dtype=np.float32)
    if cur is None and not active and not recent:
        w[:] = params.w_mid
        w[snap.order == 0] = 1.0
    else:
        if cur is not None:
            same = snap.material_ids == snap.material_ids[cur]
            near = np.abs(snap.order - snap.order[cur]) <= 1
            active |= set(np.flatnonzero(same & near).tolist())
        w[list(recent)] = params.w_mid
        w[list(active)] = 1.0
    w[snap.closed] = 0.0
    return w
