"""The comment beside a hook (M8, docs/4-dev-plan.md): the prompt, the answer's cleaning, the cache, the fallback."""
from most.engine.comment import Commenter, clean_comment, comment_prompt
from most.models.client import ModelError

ARGS = dict(path="Electrodynamics › 6 Electromagnetic waves", summary="Waves from Maxwell's equations.",
            excerpt="Die Wellengleichung folgt aus den Maxwellgleichungen.")


def test_the_system_message_is_the_same_for_every_post():
    a = comment_prompt("Why is the sky blue?", **ARGS)
    b = comment_prompt("How do antennas work?", **ARGS)
    assert a[0] == b[0] and a[0]["role"] == "system"
    assert "1-2 short sentences" in a[0]["content"] and "English" in a[0]["content"]


def test_the_prompt_holds_the_post_the_path_the_summary_and_the_excerpt():
    user = comment_prompt("Why is the sky blue?", **ARGS)[1]["content"]
    for part in ("Why is the sky blue?", ARGS["path"], ARGS["summary"], ARGS["excerpt"]):
        assert part in user


def test_a_huge_excerpt_is_cut_and_the_post_and_path_stay():
    msgs = comment_prompt("Why is the sky blue?", ARGS["path"], ARGS["summary"], "wave " * 5000, max_bytes=6000)
    total = sum(len(m["content"].encode()) for m in msgs)
    assert total <= 6000
    assert "Why is the sky blue?" in msgs[1]["content"] and ARGS["path"] in msgs[1]["content"]


def test_cleaning_drops_think_quotes_and_markdown():
    assert clean_comment('<think>hm</think>\n"**This** is about waves."') == "This is about waves."
    assert clean_comment("Comment: `waves` here.") == "waves here."


def test_cleaning_keeps_two_sentences_and_a_length_cap():
    out = clean_comment("One. Two? Three! Four.")
    assert out == "One. Two?"
    assert len(clean_comment("word " * 200)) <= 280


def test_cleaning_nothing_gives_nothing():
    assert clean_comment("") == "" and clean_comment("<think>x</think>  ") == "" and clean_comment('""') == ""


class FakeChat:
    def __init__(self, answer="This post is about waves; the chapter derives them.", error=None):
        self.calls, self.answer, self.error = 0, answer, error

    def chat(self, role, messages, **kw):
        assert role == "comment"
        self.calls += 1
        if self.error:
            raise self.error
        return self.answer


def test_the_same_post_and_place_are_asked_once():
    fake = FakeChat()
    c = Commenter(fake)
    a = c.comment("Why is the sky blue?", key=(1, 2), **ARGS)
    b = c.comment("Why is the sky blue?", key=(1, 2), **ARGS)
    assert a.source == b.source == "model" and a.text == b.text and fake.calls == 1


def test_a_model_error_gives_no_comment_with_the_reason():
    out = Commenter(FakeChat(error=ModelError("comment: timeout after 8s"))).comment("post", key=(1, 2), **ARGS)
    assert out.source == "none" and out.text == "" and "timeout" in out.reason


def test_an_empty_answer_gives_no_comment():
    out = Commenter(FakeChat(answer="<think>x</think>")).comment("post", key=(1, 2), **ARGS)
    assert out.source == "none" and out.reason == "empty answer"


def test_without_a_comment_role_there_is_no_comment():
    out = Commenter(None).comment("post", key=(1, 2), **ARGS)
    assert out.source == "none" and out.reason == "no comment role"


def test_a_long_second_sentence_is_dropped_not_cut_mid_word():
    first = "This post is about Fourier series and the chapter defines them."
    out = clean_comment(first + " " + "It goes on and on " * 20 + "until the end.")
    assert out == first
