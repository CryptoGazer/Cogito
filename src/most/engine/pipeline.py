"""Engine: posts + progress -> decision with a full trace of why.

`evaluate_screen` takes every post seen on one screenshot (a YouTube grid, 2–3 Telegram posts) and scores
them together: one embedding request, (posts × sections) matrices. The item with the largest evidence wins
and its decision is the screen's; every item also keeps the decision it would get alone
(docs/3-architecture.md, section 4, «Несколько постов на экране»). `evaluate` is a screen of one post.

Never raises on bad input or a model failure: it waits and names the reason.
The same functions serve tests, the CLI (`most probe`) and the API (`/api/probe`).
"""
from __future__ import annotations

import dataclasses
import math
from typing import Any, Sequence

from most.config import EngineParams
from most.engine.progress import ProgressState, active_weights
from most.engine.recommend.base import Recommender
from most.engine.retrieve import query_text, retrieve_batch
from most.engine.score import History, ScoreResult, score_batch
from most.engine.snapshot import LibrarySnapshot
from most.engine.types import Decision, Post, RuleResult, ScreenDecision, Trace
from most.models.client import Embedder, ModelError

TOP_IN_TRACE = 10


class Engine:
    def __init__(self, snap: LibrarySnapshot, embedder: Embedder, recommender: Recommender, params: EngineParams):
        self.snap, self.embedder, self.recommender, self.params = snap, embedder, recommender, params

    def _wait(self, reason: str, qt: str, rules=(), hits=(), top=(), median_z=0.0, peak=0.0) -> Decision:
        trace = Trace(qt, tuple(hits), tuple(top), median_z, peak, tuple(rules), self.params)
        return Decision("wait", reason, None, None, self.recommender.name, 1.0, trace)

    def evaluate(self, post: Post, state: ProgressState, history: History = (), now: float = 0.0) -> Decision:
        return self.evaluate_screen([post], state, history, now).decision

    def evaluate_screen(self, posts: Sequence[Post], state: ProgressState, history: History = (),
                        now: float = 0.0) -> ScreenDecision:
        posts = list(posts)
        qts = [query_text(p, self.params.max_query_words) for p in posts]
        live = [i for i, q in enumerate(qts) if q.strip()]
        no_text = self._wait("no_text", "", [RuleResult("text", False, "post has no text, topic or formulas")])
        items: list[Decision] = [dataclasses.replace(no_text, trace=dataclasses.replace(no_text.trace, query_text=q))
                                 for q in qts]
        if not live:
            return ScreenDecision(no_text, None, tuple(items))

        if self.snap.n == 0:
            for i in live:
                items[i] = self._wait("no_library", qts[i], [RuleResult("library", False, "library is empty")])
            return ScreenDecision(items[live[0]], live[0], tuple(items))
        try:
            rs = retrieve_batch([posts[i] for i in live], self.snap, self.embedder, self.params)
        except ModelError as e:
            for i in live:
                items[i] = self._wait("model_error", qts[i], [RuleResult("model", False, str(e))])
            return ScreenDecision(items[live[0]], live[0], tuple(items))

        w = active_weights(self.snap, state, self.params)
        results = score_batch(rs, w, self.snap, self.params, history, now, screen_items=len(posts))
        for i, r, res in zip(live, rs, results):
            items[i] = self._decide(posts[i], state, r, res)

        shows = [i for i in live if items[i].action == "show"]
        if shows:
            def strength(i: int):  # larger evidence, then larger weight, then smaller section id, then earlier item
                top = items[i].trace.top[0]
                return (-top.e, -top.w, top.section_id, i)
            pick = min(shows, key=strength)
        else:
            by_res = dict(zip(live, results))
            pick = min(live, key=lambda i: (-(by_res[i].z_best - by_res[i].z_eff), i))  # closest to passing
        return ScreenDecision(items[pick], pick, tuple(items))

    def _decide(self, post: Post, state: ProgressState, r, res: ScoreResult) -> Decision:
        top = res.scores[:TOP_IN_TRACE]
        choice = self.recommender.decide(res.scores, {"post": post, "state": state})
        if choice.action != "show" or choice.section_idx is None:
            return self._wait(res.reason if res.reason != "ok" else "below_background", r.query_text,
                              res.rules, r.term_hits, top, res.median_z, res.peak)
        pick = res.scores[choice.section_idx]
        if choice.section_idx != 0:
            top = [pick, *(s for s in top if s.section_id != pick.section_id)][:TOP_IN_TRACE]
        trace = Trace(r.query_text, r.term_hits, tuple(top), res.median_z, res.peak, tuple(res.rules), self.params)
        return Decision("show", "ok", pick.section_id, pick.best_chunk_id, self.recommender.name, choice.prob, trace)


def _clean(x: Any) -> Any:
    if isinstance(x, float):
        return None if not math.isfinite(x) else round(x, 6)
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return x


def decision_to_json(d: Decision) -> dict:
    return _clean(dataclasses.asdict(d))


def screen_to_json(s: ScreenDecision) -> dict:
    return {"decision": decision_to_json(s.decision), "item": s.item,
            "items": [decision_to_json(d) for d in s.items]}
