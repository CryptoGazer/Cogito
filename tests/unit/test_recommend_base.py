from most.engine.recommend.base import Choice, ThresholdRecommender
from most.engine.types import SectionScore


def sc(sid, e, w=1.0, title="t"):
    return SectionScore(sid, title, 0.5, 3.0, w, e, sid * 100, 1, "embed" if e > 0 else "none")


def test_shows_highest_e():
    c = ThresholdRecommender().decide([sc(1, 0.5), sc(2, 2.0), sc(3, 1.0)], {})
    assert c == Choice("show", 1, 1.0)  # index into the given list


def test_waits_when_nothing_positive():
    assert ThresholdRecommender().decide([sc(1, 0.0), sc(2, 0.0)], {}).action == "wait"
    assert ThresholdRecommender().decide([], {}).action == "wait"


def test_tie_goes_to_larger_weight_then_smaller_section_id():
    scores = [sc(5, 1.0, w=0.5), sc(3, 1.0, w=1.0), sc(2, 1.0, w=1.0)]
    c = ThresholdRecommender().decide(scores, {})
    assert scores[c.section_idx].section_id == 2


def test_two_materials_equally_high_still_show():
    c = ThresholdRecommender().decide([sc(1, 2.0, title="Lecture: RSA"), sc(9, 2.0, title="Book: RSA")], {})
    assert c.action == "show"


def test_name():
    assert ThresholdRecommender().name == "v0"
