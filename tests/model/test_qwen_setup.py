"""Real setup-model tests: Qwen3.8-27B behind scripts/run-qwen-setup-mac.sh (role `setup`, port 13308).

Run with `uv run pytest -m model tests/model/test_qwen_setup.py` while the setup server is up.
Test data only: sections of the public golden set, never personal materials.
"""
from pathlib import Path

import pytest

from most.config import load_config
from most.eval.retrieval import load_retrieval_set
from most.library.markup import SectionContext, markup_section
from most.models.client import ModelClient

GOLDEN = Path(__file__).resolve().parents[1] / "golden" / "library" / "cases.toml"


@pytest.fixture(scope="module")
def setup_client():
    return ModelClient(load_config(profile="mac-m2-library").profile)


@pytest.fixture(scope="module")
def golden_documents():
    documents, _ = load_retrieval_set(GOLDEN)
    return documents


@pytest.mark.model
def test_setup_server_serves_the_configured_model(setup_client):
    status = setup_client.check()["setup"]
    assert status.ok, status.detail


@pytest.mark.model
def test_qwen_marks_up_one_section_with_valid_json(setup_client, golden_documents):
    doc = next(d for d in golden_documents if d.id == "rsa")
    same_subject = tuple(d.title for d in golden_documents if d.subject == doc.subject)
    markup = markup_section(setup_client, SectionContext(
        title=doc.title, text=doc.text, nearby_titles=same_subject, allowed_titles=same_subject))
    assert markup.summary
    assert 5 <= len(markup.terms) <= 15
    assert any("rsa" in term.casefold() for term in markup.terms)
    assert set(markup.prereq_titles) <= set(same_subject) - {doc.title}
