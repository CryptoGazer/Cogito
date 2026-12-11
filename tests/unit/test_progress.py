import numpy as np

from most.config import EngineParams
from most.engine.progress import ProgressState, active_weights
from tests.unit.engine_fixtures import make_snapshot

P = EngineParams(w_mid=0.5, w_min=0.1)
# ids: 1 Modular, 2 RSA, 3 DH (material 1); 4 Fourier, 5 Trig, 6 Sampling (material 2)


def w(state, closed=()):
    return [round(float(x), 6) for x in active_weights(make_snapshot(closed=closed), state, P)]


def test_current_section_and_its_neighbours_in_same_material():
    assert w(ProgressState(current=2)) == [1, 1, 1, 0.1, 0.1, 0.1]


def test_neighbours_do_not_cross_materials():
    assert w(ProgressState(current=3)) == [0.1, 1, 1, 0.1, 0.1, 0.1]


def test_picked_sections_are_active():
    assert w(ProgressState(picked=frozenset({5}))) == [0.1, 0.1, 0.1, 0.1, 1, 0.1]


def test_sections_with_open_tasks_are_active():
    assert w(ProgressState(todo_task_sections=frozenset({6}))) == [0.1, 0.1, 0.1, 0.1, 0.1, 1]


def test_recently_read_get_mid_weight():
    assert w(ProgressState(current=1, recent=frozenset({5}))) == [1, 1, 0.1, 0.1, 0.5, 0.1]


def test_empty_state_starts_of_materials_active_rest_mid():
    assert w(ProgressState()) == [1, 0.5, 0.5, 1, 0.5, 0.5]


def test_closed_section_is_always_zero():
    assert w(ProgressState(current=2, picked=frozenset({2})), closed=("RSA Cryptosystem",))[1] == 0
    assert w(ProgressState(), closed=("Modular Arithmetic",))[0] == 0


def test_unknown_ids_are_ignored():
    assert w(ProgressState(current=999, picked=frozenset({1000}))) == [1, 0.5, 0.5, 1, 0.5, 0.5]


def test_default_params_do_not_discriminate_far_chapters():
    """Owner, 2026-12-11: far chapters are not discriminated - the best match wins; closed chapters are banned."""
    snap = make_snapshot(closed=("RSA Cryptosystem",))
    got = [round(float(x), 6) for x in active_weights(snap, ProgressState(current=1, recent=frozenset({5})), EngineParams())]
    assert got == [1, 0, 1, 1, 1, 1]
