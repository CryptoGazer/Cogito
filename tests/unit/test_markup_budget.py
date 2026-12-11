"""How much of a section the markup model sees comes from the role's `prompt_bytes`, not from code (audit 2026-12-11).

At 3600 bytes the model saw the first 1.4-2.5 KB of a section; 141 of 273 sections of the dev library are longer.
A strong server (the 4090: 4 slots of 8K tokens) reads more: 12 000 bytes gave +64 % of the author's Key Terms."""
import json
import sqlite3
from types import SimpleNamespace

import pytest

from most.config import ConfigError, RoleCfg, load_config
from most.library.markup import (DEFAULT_PROMPT_BYTES, SectionContext, build_section_messages, describe_style,
                                 markup_section, markup_subject, prompt_bytes)
from most.library.markup_preview import build_section_context
from most.store.db import open_db

ANSWER = json.dumps({"summary": "A summary.", "terms": ["alpha term", "beta term", "gamma term", "delta term", "epsilon term"], "topics": ["Topic"],
                     "skills": [], "prereq_titles": [], "same_method_titles": []})
LONG = " ".join(f"word{i}" for i in range(4000))  # ~32 KB of text


class Chat:
    """A setup client with a profile, as ModelClient has."""
    def __init__(self, answer, **roles):
        self.profile = SimpleNamespace(roles={r: RoleCfg(model="m", **kw) for r, kw in roles.items()})
        self.answer, self.sent = answer, []

    def chat(self, role, messages, *, temperature):
        self.sent.append((role, messages))
        return self.answer


def prompt_size(messages):
    return sum(len(m["content"].encode("utf-8")) for m in messages)


def test_the_default_budget_is_the_old_one():
    assert DEFAULT_PROMPT_BYTES == 3600 and RoleCfg(model="m").prompt_bytes == 3600


def test_a_bigger_budget_shows_the_model_more_of_the_section():
    small = build_section_messages(SectionContext("T", LONG))[0]
    big = build_section_messages(SectionContext("T", LONG), budget=12000)[0]
    assert prompt_size(small) <= 3600 < prompt_size(big) <= 12000


def test_markup_takes_the_budget_from_the_setup_role():
    chat = Chat(ANSWER, setup={"prompt_bytes": 12000})
    markup_section(chat, SectionContext("T", LONG))
    assert 3600 < prompt_size(chat.sent[0][1]) <= 12000


def test_a_client_without_a_profile_keeps_the_default():
    class Bare:
        def chat(self, role, messages, *, temperature):
            self.messages = messages
            return ANSWER
    bare = Bare()
    markup_section(bare, SectionContext("T", LONG))
    assert prompt_size(bare.messages) <= 3600 and prompt_bytes(bare) == 3600


def test_the_subject_and_the_style_follow_their_roles_budget():
    chat = Chat(json.dumps({"vibe": "heavy", "clarifying_questions": []}), setup={"prompt_bytes": 9000})
    markup_subject(chat, "S", LONG)
    assert 3600 < prompt_size(chat.sent[0][1]) <= 9000
    style = Chat(json.dumps({"style": "Proofs from definitions, then worked problems."}), vibe={"prompt_bytes": 5000})
    describe_style(style, "S", LONG, role="vibe")
    assert style.sent[0][0] == "vibe" and prompt_size(style.sent[0][1]) <= 5000


def test_the_section_context_reads_as_much_text_as_the_budget(tmp_path):
    db = open_db(tmp_path / "most.db")
    db.execute("insert into subject(id, name) values (1, 'S')")
    db.execute("insert into material(id, subject_id, title, kind, path) values (1, 1, 'B', 'pdf', 'b.pdf')")
    db.execute("insert into section(id, material_id, title, level, ord, page_from, page_to, source) values (1, 1, 'T', 1, 0, 1, 9, 'toc')")
    for i in range(12):  # twelve chunks of ~2 KB: the old reader stopped after three
        db.execute("insert into chunk(section_id, page, text, tokens) values (1, 1, ?, 400)", (f"c{i} " + "x" * 2000,))
    db.commit()
    assert len(build_section_context(db, 1).text) >= 3600
    text = build_section_context(db, 1, budget=20000).text
    assert len(text) >= 20000 and "c9 " in text


@pytest.mark.parametrize("value", [0, -5, 500])
def test_a_budget_too_small_for_the_instructions_is_refused(tmp_path, value, monkeypatch):
    monkeypatch.setenv("MOST_TEST_KEY", "k")
    text = ("[profiles.p]\nbase_url = 'http://127.0.0.1:1/v1'\napi_key = 'env:MOST_TEST_KEY'\n"
            f"[profiles.p.roles.setup]\nmodel = 'm'\nprompt_bytes = {value}\n")
    (tmp_path / "c.toml").write_text(text)
    with pytest.raises(ConfigError, match="prompt_bytes"):
        load_config(tmp_path / "c.toml", profile="p")


def test_the_4090_reads_more_than_the_mac(monkeypatch):
    monkeypatch.setenv("COGITO_4090_KEY", "k")
    # 4 slots of 8K there: the 27B thinks up to 6144 tokens, so its prompt stays smaller
    assert load_config(profile="remote-4090").profile.roles["setup"].prompt_bytes == 6000
    for name in ("remote-4090-gptoss", "remote-4090-qwen35"):
        assert load_config(profile=name).profile.roles["setup"].prompt_bytes == 12000
    for name in ("mac-m2-library", "mac-m2-gpt-oss"):
        assert load_config(profile=name).profile.roles["setup"].prompt_bytes == 3600
