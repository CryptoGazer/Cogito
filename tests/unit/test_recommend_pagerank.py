"""Variant 2 (owner, 2026-12-11: the only recommender beside the threshold): Personalized PageRank over the
library graph, started from the post's evidence. It only re-ranks sections the post already passed the
background for, so it never shows more often than the threshold does."""
from most.engine.recommend.pagerank import PageRankRecommender
from most.engine.types import SectionScore


def sc(sid, e, w=1.0):
    return SectionScore(sid, f"s{sid}", 0.5, 3.0, w, e, sid * 100, 1, "embed" if e > 0 else "none")


def rec(ids, edges):
    """edges by section id: (a, b, weight)"""
    pos = {s: i for i, s in enumerate(ids)}
    return PageRankRecommender(list(ids), [(pos[a], pos[b], w) for a, b, w in edges])


def test_waits_when_the_post_passed_the_background_nowhere():
    r = rec([1, 2, 3], [(1, 2, 1.0)])
    assert r.decide([sc(1, 0.0), sc(2, 0.0)], {}).action == "wait"
    assert r.decide([], {}).action == "wait"


def test_one_candidate_is_shown_as_the_threshold_would():
    r = rec([1, 2, 3], [(1, 2, 1.0), (2, 3, 1.0)])
    scores = [sc(2, 1.5), sc(1, 0.0), sc(3, 0.0)]
    c = r.decide(scores, {})
    assert c.action == "show" and scores[c.section_idx].section_id == 2


def test_graph_support_wins_a_near_tie():
    # 1 and 2 both pass, 1 slightly stronger; 2 is linked to four sections that pass too: the cluster around 2 wins
    r = rec([1, 2, 3, 4, 5, 6], [(2, 3, 1.0), (2, 4, 1.0), (2, 5, 1.0), (2, 6, 1.0)])
    scores = [sc(1, 1.05), sc(2, 1.0), sc(3, 0.4), sc(4, 0.4), sc(5, 0.4), sc(6, 0.4)]
    c = r.decide(scores, {})
    assert scores[c.section_idx].section_id == 2


def test_a_clear_winner_is_not_overturned_by_its_neighbours():
    r = rec([1, 2, 3, 4], [(2, 3, 1.0), (2, 4, 1.0)])
    scores = [sc(1, 4.0), sc(2, 1.0), sc(3, 0.4), sc(4, 0.4)]
    assert scores[r.decide(scores, {}).section_idx].section_id == 1


def test_a_clear_winner_with_links_beats_a_weaker_section_without_any():
    # a linked section leaks mass to its neighbours, a section without links keeps all of it: the graph may only
    # settle a near tie, never turn a clearly stronger section into a loser (review: PageRank #2)
    r = rec([1, 2, 3], [(1, 2, 1.0)])
    scores = [sc(1, 4.0), sc(3, 3.0), sc(2, 1.0)]
    assert scores[r.decide(scores, {}).section_idx].section_id == 1
    ids = list(range(1, 12))
    r = rec(ids, [(1, k, 1.0) for k in range(2, 11)])  # a chapter at the centre of a well-marked textbook
    scores = [sc(1, 4.0), sc(11, 2.0)] + [sc(k, 0.0) for k in range(2, 11)]
    assert scores[r.decide(scores, {}).section_idx].section_id == 1


def test_a_section_without_evidence_is_never_shown_however_central():
    r = rec([1, 2, 3, 4], [(4, 1, 1.0), (4, 2, 1.0), (4, 3, 1.0)])
    scores = [sc(1, 1.0), sc(2, 1.0), sc(3, 1.0), sc(4, 0.0)]
    assert scores[r.decide(scores, {}).section_idx].section_id != 4


def test_without_edges_it_is_the_threshold():
    r = rec([1, 2, 3], [])
    scores = [sc(1, 0.5), sc(2, 2.0), sc(3, 1.0)]
    c = r.decide(scores, {})
    assert scores[c.section_idx].section_id == 2 and 0 < c.prob <= 1


def test_name():
    assert rec([1], []).name == "pagerank"


def test_made_by_name_from_the_snapshot():
    from types import SimpleNamespace

    from most.engine.recommend import make_recommender
    snap = SimpleNamespace(section_ids=[1, 2], edges=((0, 1, 0.5),))
    assert make_recommender("v0", snap).name == "v0"
    assert make_recommender("pagerank", snap).name == "pagerank"
