import json

import httpx
import numpy as np
import pytest

from most.config import Profile, RoleCfg
from most.models.client import ModelClient, ModelError, make_embedder
from most.models.fake import FakeEmbedder


# ---------- fake embedder ----------

def test_fake_is_deterministic_across_instances():
    a = FakeEmbedder().embed_query("public key encryption")
    b = FakeEmbedder().embed_query("public key encryption")
    assert np.array_equal(a, b)


def test_fake_vectors_are_unit_norm():
    m = FakeEmbedder().embed_docs(["rsa keys", "fourier series", ""], ["a", "b", "c"])
    assert m.shape == (3, FakeEmbedder.dim)
    assert m.dtype == np.float32
    assert np.allclose(np.linalg.norm(m[:2], axis=1), 1.0, atol=1e-5)


def test_fake_shared_words_are_closer():
    e = FakeEmbedder()
    q = e.embed_query("private key lost")
    d = e.embed_docs(["the private key of rsa", "cats and dogs at the beach"], ["t", "t"])
    assert q @ d[0] > q @ d[1]


def test_fake_empty_text_gives_zero_vector_without_nan():
    v = FakeEmbedder().embed_query("")
    assert not np.isnan(v).any()


# ---------- real client over a mock transport ----------

def profile(**role_kw):
    values = dict(model="emb", timeout_s=1, doc_prefix="title: {title} | text: ",
                  query_prefix="task: search result | query: ", dimensions=2)
    values.update(role_kw)
    embed = RoleCfg(**values)
    return Profile(name="t", base_url="http://srv/v1", api_key="k",
                   roles={"embed": embed, "comment": RoleCfg(model="llm", timeout_s=1)})


def embedding_handler(calls):
    def handler(request: httpx.Request):
        body = json.loads(request.content)
        calls.append((str(request.url), body))
        data = [{"index": i, "embedding": [float(len(t)), 1.0]} for i, t in enumerate(body["input"])]
        data.reverse()  # servers may return out of order
        return httpx.Response(200, json={"data": data})
    return handler


def client_with(handler, prof=None):
    return ModelClient(prof or profile(), http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_doc_and_query_prefixes_are_applied():
    calls = []
    c = client_with(embedding_handler(calls))
    c.embed_docs(["chunk text"], ["Section 1"])
    c.embed_query("meme")
    assert calls[0][1]["input"] == ["title: Section 1 | text: chunk text"]
    assert calls[1][1]["input"] == ["task: search result | query: meme"]
    assert calls[0][0] == "http://srv/v1/embeddings"
    assert calls[0][1]["model"] == "emb"
    assert calls[0][1]["encoding_format"] == "float"


def test_embeddings_are_normalized_and_in_input_order():
    c = client_with(embedding_handler([]))
    m = c.embed_docs(["a", "bbbb"], ["", ""])
    assert m.shape == (2, 2)
    assert np.allclose(np.linalg.norm(m, axis=1), 1.0)
    assert m[1, 0] > m[0, 0]  # longer text -> larger first component, order kept


def test_large_batches_are_split_by_32():
    calls = []
    c = client_with(embedding_handler(calls))
    m = c.embed_docs([f"t{i}" for i in range(100)], [""] * 100)
    assert [len(b["input"]) for _, b in calls] == [32, 32, 32, 4]
    assert m.shape[0] == 100


def test_batch_size_comes_from_profile():
    calls = []
    c = client_with(embedding_handler(calls), profile(batch_size=2))
    c.embed_queries(["a", "b", "c", "d", "e"])
    assert [len(body["input"]) for _, body in calls] == [2, 2, 1]


def test_role_base_url_is_used():
    calls = []
    c = client_with(embedding_handler(calls), profile(base_url="http://other/v1"))
    c.embed_query("x")
    assert calls[0][0] == "http://other/v1/embeddings"


def test_server_error_is_model_error():
    c = client_with(lambda r: httpx.Response(500, text="boom"))
    with pytest.raises(ModelError, match="500"):
        c.embed_query("x")


def test_timeout_is_model_error():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)
    c = client_with(handler)
    with pytest.raises(ModelError, match="timeout"):
        c.embed_query("x")


@pytest.mark.parametrize("bad", [[1.0], [1.0, 2.0, 3.0], [float("nan"), 1.0], [float("inf"), 1.0]])
def test_bad_embedding_dimension_or_values_are_model_errors(bad):
    def handler(request):
        return httpx.Response(200, content=json.dumps({"data": [{"index": 0, "embedding": bad}]},
                                                       allow_nan=True).encode())
    with pytest.raises(ModelError, match="embed"):
        client_with(handler).embed_query("x")


def test_missing_or_duplicate_embedding_rows_are_model_errors():
    def handler(request):
        return httpx.Response(200, json={"data": [
            {"index": 0, "embedding": [1.0, 0.0]},
            {"index": 0, "embedding": [0.0, 1.0]},
        ]})
    with pytest.raises(ModelError, match="indices"):
        client_with(handler).embed_queries(["a", "b"])


def test_different_dimensions_between_batches_are_model_errors():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        vector = [1.0, 0.0] if calls == 1 else [1.0, 0.0, 0.0]
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": vector}]})

    with pytest.raises(ModelError, match="dimensions differ"):
        client_with(handler, profile(batch_size=1, dimensions=None)).embed_queries(["a", "b"])


def test_document_metadata_lengths_must_match():
    with pytest.raises(ModelError, match="same length"):
        client_with(embedding_handler([])).embed_docs(["a", "b"], ["one"])


def test_document_prefix_can_use_subject_material_and_section():
    calls = []
    p = profile(doc_prefix="Subject: {subject}\nMaterial: {material}\nSection: {title}\n\n")
    client_with(embedding_handler(calls), p).embed_docs(
        ["chunk"], ["RSA"], subjects=["Security"], materials=["Crypto 101"]
    )
    assert calls[0][1]["input"] == ["Subject: Security\nMaterial: Crypto 101\nSection: RSA\n\nchunk"]


def test_index_model_id_changes_with_model_dimension_or_prefix():
    def model_id(**kw):
        return ModelClient(Profile("x", "http://x/v1", "none", {"embed": RoleCfg(**kw)})).model_id
    base = dict(model="qwen3-embedding-4b-q8_0", dimensions=2560, doc_prefix="Section: {title}\n",
                query_prefix="Instruct: retrieval\nQuery: ")
    original = model_id(**base)
    assert model_id(**{**base, "model": "qwen3-embedding-4b-q4_k_m"}) != original
    assert model_id(**{**base, "dimensions": 1536}) != original
    assert model_id(**{**base, "query_prefix": "Instruct: changed\nQuery: "}) != original
    assert "qwen3-embedding-4b-q8_0" in original and "d2560" in original


def test_chat_returns_message_content():
    def handler(request):
        body = json.loads(request.content)
        assert body["model"] == "llm"
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})
    assert client_with(handler).chat("comment", [{"role": "user", "content": "x"}]) == "hi"


def setup_profile(**setup_kw):
    values = dict(model="thinker", timeout_s=1)
    values.update(setup_kw)
    return Profile(name="t", base_url="http://srv/v1", api_key="k", roles={"setup": RoleCfg(**values)})


def chat_reply(message: dict, finish_reason: str = "stop", calls: list | None = None):
    def handler(request):
        if calls is not None:
            calls.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": message, "finish_reason": finish_reason}]})
    return handler


def test_chat_returns_answer_without_separated_reasoning():
    reply = {"content": '{"summary": "s"}', "reasoning_content": "let me think about RSA"}
    assert client_with(chat_reply(reply), setup_profile()).chat("setup", []) == '{"summary": "s"}'


def test_chat_strips_inline_think_block():
    reply = {"content": '<think>\nlet me think\n</think>\n\n{"summary": "s"}'}
    assert client_with(chat_reply(reply), setup_profile()).chat("setup", []) == '{"summary": "s"}'


def test_chat_role_defaults_are_sent_and_caller_overrides_them():
    calls = []
    c = client_with(chat_reply({"content": "{}"}, calls=calls), setup_profile(max_tokens=4096, thinking=True))
    c.chat("setup", [{"role": "user", "content": "x"}])
    c.chat("setup", [{"role": "user", "content": "x"}], max_tokens=16, temperature=0.1)
    assert calls[0]["max_tokens"] == 4096
    assert calls[0]["chat_template_kwargs"] == {"enable_thinking": True}
    assert calls[1]["max_tokens"] == 16 and calls[1]["temperature"] == 0.1


def test_chat_without_role_defaults_sends_no_generation_limits():
    calls = []
    client_with(chat_reply({"content": "hi"}, calls=calls), setup_profile()).chat("setup", [])
    assert "max_tokens" not in calls[0] and "chat_template_kwargs" not in calls[0]


def test_chat_truncated_at_max_tokens_is_model_error():
    reply = {"content": "", "reasoning_content": "a very long thought"}
    with pytest.raises(ModelError, match="max_tokens"):
        client_with(chat_reply(reply, finish_reason="length"), setup_profile(max_tokens=8)).chat("setup", [])


@pytest.mark.parametrize("body", [{}, {"choices": []}, {"choices": [{"message": {"content": 5}}]}])
def test_malformed_chat_response_is_model_error(body):
    with pytest.raises(ModelError, match="setup"):
        client_with(lambda r: httpx.Response(200, json=body), setup_profile()).chat("setup", [])


def test_unknown_role_is_model_error():
    with pytest.raises(ModelError, match="vlm"):
        client_with(lambda r: httpx.Response(200)).chat("vlm", [])


def test_check_reports_each_role():
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "emb"}]})
        return embedding_handler([])(request)
    status = client_with(handler).check()
    assert status["embed"].ok and not status["comment"].ok
    assert "dimension=2" in status["embed"].detail
    assert "llm" in status["comment"].detail


def test_make_embedder_fake_profile_gives_fake():
    p = Profile(name="fake", base_url="fake://", api_key="none", roles={"embed": RoleCfg(model="fake-embed-256")})
    e = make_embedder(p)
    assert isinstance(e, FakeEmbedder)
    assert e.model_id == "fake-embed-256"


def test_embed_queries_batches_with_query_prefix():
    calls = []
    c = client_with(embedding_handler(calls))
    m = c.embed_queries(["a", "b", "c"])
    assert m.shape[0] == 3
    assert calls[0][1]["input"] == ["task: search result | query: " + t for t in "abc"]


def test_fake_embed_queries_matches_embed_query():
    e = FakeEmbedder()
    assert np.array_equal(e.embed_queries(["x y", "z"])[1], e.embed_query("z"))


def test_fake_embedder_reads_any_alphabet():
    e = FakeEmbedder()
    assert np.linalg.norm(e.embed_query("ключ шифр")) > 0
    assert float(e.embed_query("Maßeinheiten") @ e.embed_query("ma einheiten")) < 0.99


def test_json_output_role_asks_the_server_for_json():
    """gpt-oss writes LaTeX like \\(P\\) inside JSON strings: 0/3 valid; with the server's JSON grammar 3/3
    (docs/reviews/2026-12-10-markup-speed-bench.md)."""
    calls = []
    client_with(chat_reply({"content": "{}"}, calls=calls), setup_profile(json_output=True)).chat("setup", [])
    client_with(chat_reply({"content": "{}"}, calls=calls), setup_profile()).chat("setup", [])
    assert calls[0]["response_format"] == {"type": "json_object"}
    assert "response_format" not in calls[1]


def test_reasoning_effort_goes_to_the_chat_template_next_to_thinking():
    calls = []
    client_with(chat_reply({"content": "{}"}, calls=calls), setup_profile(reasoning_effort="low")).chat("setup", [])
    client_with(chat_reply({"content": "{}"}, calls=calls),
                setup_profile(reasoning_effort="medium", thinking=False)).chat("setup", [])
    assert calls[0]["chat_template_kwargs"] == {"reasoning_effort": "low"}
    assert calls[1]["chat_template_kwargs"] == {"enable_thinking": False, "reasoning_effort": "medium"}


# ---------- shorter vectors (EmbeddingGemma: the start of a vector is a vector too) ----------

def test_truncate_keeps_the_start_of_each_vector_and_normalizes_again():
    def handler(request):
        n = len(json.loads(request.content)["input"])
        return httpx.Response(200, json={"data": [{"index": i, "embedding": [3.0, 4.0, 12.0, 0.0]} for i in range(n)]})
    c = client_with(handler, profile(dimensions=4, truncate=2))
    m = c.embed_queries(["a", "b"])
    assert m.shape == (2, 2)
    assert np.allclose(m[0], [0.6, 0.8])
    assert c.dimensions == 2


def test_truncate_makes_its_own_index_and_leaves_existing_ones_alone():
    def model_id(**kw):
        return ModelClient(Profile("x", "http://x/v1", "none", {"embed": RoleCfg(**kw)})).model_id
    base = dict(model="embeddinggemma-300m-q8_0", dimensions=768, doc_prefix="title: {title} | text: ",
                query_prefix="task: search result | query: ")
    full, short = model_id(**base), model_id(**base, truncate=256)
    assert full != short and "-d768-" in full and "-d256-" in short
    # libraries built before truncate existed keep their folder: the Qwen index of a dev library
    qwen = dict(model="qwen3-embedding-4b-q8_0", dimensions=2560,
                doc_prefix="Subject: {subject}\nMaterial: {material}\nSection: {title}\n\n",
                query_prefix="Instruct: Given a study-related query, social-media post, or on-screen item, retrieve "
                             "passages from the user's study materials that explain the same concept, mechanism, "
                             "formula, or skill. Ignore superficial word overlap and prefer genuinely relevant "
                             "educational material.\nQuery: ")
    assert model_id(**qwen) == "qwen3-embedding-4b-q8_0-d2560-f1a56e2a1cf7"


@pytest.mark.parametrize("truncate", [0, 1000])
def test_truncate_must_fit_inside_the_vector(tmp_path, truncate):
    from most.config import ConfigError, load_config
    cfg = tmp_path / "c.toml"
    cfg.write_text(f'profile = "p"\n[profiles.p]\nbase_url = "http://x/v1"\n[profiles.p.roles.embed]\n'
                   f'model = "e"\ndimensions = 768\ntruncate = {truncate}\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="truncate"):
        load_config(cfg)


def two_key_profile():
    return Profile(name="t", base_url="http://srv/v1", api_key="none",
                   roles={"embed": RoleCfg(model="emb", timeout_s=1, dimensions=2),
                          "comment": RoleCfg(model="llm", timeout_s=1, base_url="http://tun/v1",
                                             api_key="env:MOST_TEST_ROLE_KEY")})


def test_a_role_key_overrides_the_profile_key(monkeypatch):
    monkeypatch.setenv("MOST_TEST_ROLE_KEY", "abc")
    seen = {}

    def handler(request):
        seen[(request.method, request.url.host, request.url.path)] = request.headers["authorization"]
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "llm"}]})
        if request.url.path.endswith("/embeddings"):
            return embedding_handler([])(request)
        if json.loads(request.content).get("stream"):
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n')
        return httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]})

    c = client_with(handler, two_key_profile())
    assert c.chat("comment", [{"role": "user", "content": "x"}]) == "hi"
    assert "".join(c.stream_chat("comment", [{"role": "user", "content": "x"}])) == "hi"
    assert c.probe("comment") == (True, "running")
    c.embed_query("q")
    assert seen[("POST", "tun", "/v1/chat/completions")] == "Bearer abc"
    assert seen[("GET", "tun", "/v1/models")] == "Bearer abc"
    assert seen[("POST", "srv", "/v1/embeddings")] == "Bearer none"


def test_a_role_key_from_a_missing_variable_only_stops_that_role(monkeypatch):
    monkeypatch.delenv("MOST_TEST_ROLE_KEY", raising=False)
    c = client_with(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "hi"}}]}), two_key_profile())
    with pytest.raises(ModelError, match="MOST_TEST_ROLE_KEY.*not set"):
        c.chat("comment", [{"role": "user", "content": "x"}])
    ok, detail = c.probe("comment")
    assert not ok and "MOST_TEST_ROLE_KEY" in detail and "not set" in detail
    assert not c.check()["comment"].ok
