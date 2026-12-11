import pytest

from most.config import EngineParams
from most.engine.pipeline import Engine
from most.engine.recommend.base import ThresholdRecommender
from most.eval.cases import Case, load_cases, run_cases, sweep
from most.models.fake import FakeEmbedder
from tests.unit.engine_fixtures import LIB, make_snapshot

RSA_TEXT = LIB[1][2][0]
FOURIER_TEXT = LIB[3][2][0]

CASES_TOML = '''
[[case]]
id = "rsa-direct"
post = "%s"
at = ["RSA"]
expect = "RSA Cryptosystem"
tags = ["direct"]

[[case]]
id = "fourier-direct"
post = "%s"
expect = "Fourier Series"
tags = ["direct"]

[[case]]
id = "pizza"
post = "my cat loves this pizza honestly"
expect = "none"
tags = ["off_topic"]

[[case]]
id = "trap-wrong-section"
post = "%s"
expect = "Diffie-Hellman Key Exchange"
tags = ["trap"]
''' % (RSA_TEXT, FOURIER_TEXT, RSA_TEXT)


@pytest.fixture
def cases(tmp_path):
    p = tmp_path / "cases.toml"
    p.write_text(CASES_TOML, encoding="utf-8")
    return load_cases(p)


def engine(params=EngineParams()):
    snap = make_snapshot()
    return Engine(snap, FakeEmbedder(), ThresholdRecommender(), params), snap


def test_load_cases_reads_all_fields(cases):
    assert [c.id for c in cases] == ["rsa-direct", "fourier-direct", "pizza", "trap-wrong-section"]
    assert cases[0].at == ("RSA",) and cases[2].expect == "none" and cases[0].tags == ("direct",)


def test_load_cases_rejects_unknown_tag(tmp_path):
    p = tmp_path / "bad.toml"
    p.write_text('[[case]]\nid="x"\npost="y"\nexpect="none"\ntags=["oops"]\n', encoding="utf-8")
    with pytest.raises(ValueError, match="oops"):
        load_cases(p)


def test_report_metrics(cases):
    eng, snap = engine()
    rep = run_cases(eng, snap, cases)
    by = {r.case.id: r for r in rep.results}
    assert by["rsa-direct"].passed and by["rsa-direct"].got == "RSA Cryptosystem"
    assert by["pizza"].passed and by["pizza"].got == "none"
    assert not by["trap-wrong-section"].passed  # shows RSA, expected DH
    assert rep.hit1 == pytest.approx(2 / 3)       # over cases expecting a section
    assert rep.hit3 >= rep.hit1
    assert rep.false_show_rate == 0.0              # over cases expecting none
    assert rep.by_tag["direct"] == pytest.approx(1.0)
    assert rep.by_tag["trap"] == 0.0


def test_failures_carry_reason_and_top(cases):
    eng, snap = engine()
    rep = run_cases(eng, snap, cases)
    bad = next(r for r in rep.results if not r.passed)
    assert bad.reason and bad.top


def test_sweep_over_grid(cases):
    _, snap = engine()
    rows = sweep(snap, FakeEmbedder(), cases, EngineParams(), z_mins=[2.0, 50.0], deltas=[1.5])
    assert [(r["z_min"], r["delta"]) for r in rows] == [(2.0, 1.5), (50.0, 1.5)]
    assert rows[1]["hit1"] <= rows[0]["hit1"]
    assert rows[1]["false_show_rate"] == 0.0
