import numpy as np
import pytest

from most.store.index import VectorIndex, VectorIndexError


def test_save_and_load_roundtrip(tmp_path):
    idx = VectorIndex(tmp_path, "embed-a")
    arr = np.random.default_rng(0).random((4, 8), dtype=np.float32)
    idx.save("chunks", arr)
    assert np.array_equal(idx.load("chunks"), arr)
    assert idx.exists("chunks")


def test_other_model_is_other_folder(tmp_path):
    VectorIndex(tmp_path, "embed-a").save("chunks", np.zeros((1, 2), np.float32))
    other = VectorIndex(tmp_path, "embed-b")
    assert not other.exists("chunks")
    assert (tmp_path / "index" / "embed-a" / "chunks.npy").exists()


def test_model_id_with_slashes_and_colons_is_safe(tmp_path):
    idx = VectorIndex(tmp_path, "user/embed:Q8_0")
    idx.save("sections", np.zeros((1, 2), np.float32))
    assert idx.exists("sections")
    assert len(list((tmp_path / "index").iterdir())) == 1


def test_load_missing_raises_filenotfound(tmp_path):
    with pytest.raises(FileNotFoundError):
        VectorIndex(tmp_path, "x").load("nope")


def test_configured_dimension_rejects_incompatible_vectors(tmp_path):
    idx = VectorIndex(tmp_path, "qwen", dimensions=2560)
    with pytest.raises(VectorIndexError, match="2560"):
        idx.save("chunks", np.zeros((2, 1024), np.float32))


def test_configured_dimension_is_checked_on_load(tmp_path):
    loose = VectorIndex(tmp_path, "qwen")
    loose.save("sections", np.zeros((2, 1024), np.float32))
    with pytest.raises(VectorIndexError, match="2560"):
        VectorIndex(tmp_path, "qwen", dimensions=2560).load("sections")
