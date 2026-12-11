import pytest


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Isolated data directory: MOST_DATA_DIR points into tmp."""
    d = tmp_path / "most-data"
    d.mkdir()
    monkeypatch.setenv("MOST_DATA_DIR", str(d))
    return d
