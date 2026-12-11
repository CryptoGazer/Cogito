"""Recommenders: variant 0 (threshold) and variant 2 (Personalized PageRank); chosen in config.toml [recommender]."""
from __future__ import annotations

from most.engine.recommend.base import Recommender, ThresholdRecommender
from most.engine.recommend.pagerank import PageRankRecommender


def make_recommender(name: str, snap) -> Recommender:
    """The recommender `name` for this library snapshot (PageRank walks its graph, so it is rebuilt with it)."""
    if name == "pagerank":
        return PageRankRecommender([int(s) for s in snap.section_ids], snap.edges)
    return ThresholdRecommender()
