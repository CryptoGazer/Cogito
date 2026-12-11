import pytest

from most.config import ConfigError, EngineParams, load_config

BASE = """
profile = "local"

[profiles.local]
base_url = "http://127.0.0.1:13305/api/v1"
api_key = "lemonade"

[profiles.local.roles.embed]
model = "embed-gemma"
timeout_s = 5
batch_size = 8
dimensions = 2
doc_prefix = "title: {title} | text: "
query_prefix = "task: search result | query: "

[profiles.local.roles.comment]
model = "qwen3-1.7b"
timeout_s = 10

[profiles.remote]
base_url = "http://127.0.0.1:13306/v1"
api_key = "env:MOST_TEST_KEY"

[profiles.remote.roles.embed]
model = "embed-gemma"
base_url = "http://127.0.0.1:13307/v1"
timeout_s = 5

[profiles.remote.roles.comment]
model = "qwen3-4b"
timeout_s = 10
"""


def write(tmp_path, text):
    p = tmp_path / "config.toml"
    p.write_text(text, encoding="utf-8")
    return p


def test_default_profile_and_roles(tmp_path):
    cfg = load_config(write(tmp_path, BASE))
    assert cfg.profile.name == "local"
    assert cfg.profile.roles["embed"].model == "embed-gemma"
    assert cfg.profile.roles["embed"].query_prefix == "task: search result | query: "
    assert cfg.profile.roles["embed"].batch_size == 8
    assert cfg.profile.roles["embed"].dimensions == 2


def test_role_base_url_falls_back_to_profile(tmp_path):
    cfg = load_config(write(tmp_path, BASE))
    assert cfg.profile.url_for("comment") == "http://127.0.0.1:13305/api/v1"


def test_role_base_url_overrides_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_TEST_KEY", "secret")
    cfg = load_config(write(tmp_path, BASE), profile="remote")
    assert cfg.profile.url_for("embed") == "http://127.0.0.1:13307/v1"
    assert cfg.profile.url_for("comment") == "http://127.0.0.1:13306/v1"


def test_env_profile_overrides_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_PROFILE", "remote")
    monkeypatch.setenv("MOST_TEST_KEY", "secret")
    cfg = load_config(write(tmp_path, BASE))
    assert cfg.profile.name == "remote"
    assert cfg.profile.api_key == "secret"


def test_missing_env_key_is_config_error(tmp_path, monkeypatch):
    monkeypatch.delenv("MOST_TEST_KEY", raising=False)
    with pytest.raises(ConfigError, match="MOST_TEST_KEY"):
        load_config(write(tmp_path, BASE), profile="remote")


def test_unknown_profile_is_config_error(tmp_path):
    with pytest.raises(ConfigError, match="nope"):
        load_config(write(tmp_path, BASE), profile="nope")


def test_engine_defaults_when_section_missing(tmp_path):
    cfg = load_config(write(tmp_path, BASE))
    assert cfg.engine == EngineParams()
    assert cfg.engine.lam == 0.0


def test_engine_section_overrides_some_keys(tmp_path):
    cfg = load_config(write(tmp_path, BASE + "\n[engine]\nz_min = 3.0\n"))
    assert cfg.engine.z_min == 3.0
    assert cfg.engine.delta == EngineParams().delta


def test_unknown_engine_key_is_config_error(tmp_path):
    with pytest.raises(ConfigError, match="zmin"):
        load_config(write(tmp_path, BASE + "\n[engine]\nzmin = 3.0\n"))


@pytest.mark.parametrize("name", ["fake", "local", "mac-m2-library", "mac-m2-gpt-oss", "remote-4090",
                                  "remote-4090-gptoss", "remote-4090-qwen35", "mac-m2-qwen-embed",
                                  "mac-m2-gemma-256"])
def test_shipped_config_profiles_load(name, monkeypatch):
    monkeypatch.setenv("COGITO_4090_KEY", "test-key")  # remote-4090 reads its server key from the environment
    cfg = load_config(profile=name)
    assert "embed" in cfg.profile.roles


def test_remote_4090_key_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("COGITO_4090_KEY", "secret-from-env")
    assert load_config(profile="remote-4090").profile.api_key == "secret-from-env"
    monkeypatch.delenv("COGITO_4090_KEY")
    with pytest.raises(ConfigError, match="COGITO_4090_KEY"):
        load_config(profile="remote-4090")


@pytest.mark.parametrize("name", ["mac-m2-library", "mac-m2-gpt-oss", "local", "mac-m2-gemma-256"])
def test_library_embeddings_are_embeddinggemma_with_the_model_card_prompts(name):
    # owner, 2026-12-10: the embed role of the model basket (docs/4-dev-plan.md), on the FastFlowLM list
    role = load_config(profile=name).profile.roles["embed"]
    assert role.model == "embeddinggemma-300m-q8_0"
    assert role.dimensions == 768
    assert role.doc_prefix.startswith("title: ") and role.doc_prefix.endswith(" | text: ")
    assert role.query_prefix == "task: search result | query: "
    assert role.truncate == (256 if name == "mac-m2-gemma-256" else None)


def test_qwen_comparison_profile_is_the_exact_former_baseline():
    role = load_config(profile="mac-m2-qwen-embed").profile.roles["embed"]
    assert role.model == "qwen3-embedding-4b-q8_0"
    assert role.dimensions == 2560
    assert role.batch_size == 8
    assert role.doc_prefix.startswith("Subject: {subject}")
    assert role.query_prefix.startswith("Instruct: ")
    assert "\nQuery: " in role.query_prefix


def test_mac_profile_setup_role_is_qwen38_27b_on_its_own_server():
    profile = load_config(profile="mac-m2-library").profile
    role = profile.roles["setup"]
    assert role.model == "qwen3.8-27b-ud-iq3_xxs"
    assert profile.url_for("setup") == "http://127.0.0.1:13308/v1"
    assert profile.url_for("embed") == "http://127.0.0.1:13307/v1"
    assert role.thinking is False  # P2 (2026-12-10): 35 s per section instead of 170 s, JSON 4/4
    assert role.parallel == 4  # approach 4 (2026-12-10): 4 sections in flight, 2.07x throughput, same quality
    assert role.max_tokens and role.max_tokens >= 2048
    assert role.timeout_s >= 300


def test_parallel_sections_default_to_one_and_must_be_positive(tmp_path):
    assert load_config(profile="fake").profile.roles["embed"].parallel == 1
    bad = BASE.replace("batch_size = 8", "batch_size = 8\nparallel = 0")
    with pytest.raises(ConfigError, match="positive"):
        load_config(write(tmp_path, bad))


def test_gpt_oss_profile_runs_the_markup_on_the_same_port():
    profile = load_config(profile="mac-m2-gpt-oss").profile
    role = profile.roles["setup"]
    assert role.model == "gpt-oss-20b-mxfp4"
    assert profile.url_for("setup") == "http://127.0.0.1:13308/v1"
    assert role.reasoning_effort == "low" and role.json_output is True
    assert role.parallel == 1  # four at once gave nothing on MoE: 3.03 vs 2.99 sections per minute


def test_unknown_reasoning_effort_is_config_error(tmp_path):
    bad = BASE.replace("batch_size = 8", "batch_size = 8\nreasoning_effort = \"max\"")
    with pytest.raises(ConfigError, match="reasoning_effort"):
        load_config(write(tmp_path, bad))


def test_non_positive_max_tokens_is_config_error(tmp_path):
    bad = BASE.replace("batch_size = 8", "batch_size = 8\nmax_tokens = 0")
    with pytest.raises(ConfigError, match="positive"):
        load_config(write(tmp_path, bad))


@pytest.mark.parametrize("old,new", [("batch_size = 8", "batch_size = 0"),
                                      ("dimensions = 2", "dimensions = 0")])
def test_non_positive_embedding_limits_are_config_errors(tmp_path, old, new):
    bad = BASE.replace(old, new)
    with pytest.raises(ConfigError, match="positive"):
        load_config(write(tmp_path, bad))


@pytest.mark.parametrize("name", ["remote-4090", "remote-4090-gptoss", "remote-4090-qwen35"])
def test_4090_vlm_is_8b_q4_with_a_short_answer_cap(name, monkeypatch):
    """VLM basket 2026-12-11: Q4_K_M keeps Q8_0 quality at 1.55x speed; a looping answer stops at the cap and goes to OCR."""
    monkeypatch.setenv("COGITO_4090_KEY", "test-key")
    vlm = load_config(profile=name).profile.roles["vlm"]
    assert vlm.model == "qwen3-vl-8b-q4" and vlm.max_tokens == 1024


def test_shipped_config_keeps_the_grid_threshold_off():
    """#26 (docs/test-results.md): on made-up posts grid_bonus 0.25 cut everyday grids with a show 3/10 -> 1/10, but on real
    YouTube titles (2026-12-11) no everyday grid showed anything even at 0 (0/16) and the hooks were the same at 0, 0.25 and
    0.5. Owner: turn it on only if a measurement proves it - real data did not, so it stays at weight 0."""
    assert load_config().engine.grid_bonus == 0.0


@pytest.mark.parametrize("name", ["remote-4090", "mac-m2-library", "fake"])
def test_shipped_config_shows_a_hook_from_z_3_with_gemma(name, monkeypatch):
    """Owner, 2026-12-11: z_min = 3.0 with EmbeddingGemma. On real YouTube titles 2.5 gave 1/71 false posts and 2/16
    everyday grids with a show, 3.0 none with the same hooks (8/12); Pasha's Mac set: 16.7 % -> 6.7 % false, right 70.5 %
    at both (docs/test-results.md, «Gemma против Qwen»)."""
    monkeypatch.setenv("COGITO_4090_KEY", "test-key")
    monkeypatch.delenv("MOST_ENGINE", raising=False)
    assert load_config(profile=name).engine.z_min == 3.0


# ---------- engine thresholds from the config, a profile or the environment, never from code alone ----------

def test_a_profile_sets_its_own_engine_thresholds(tmp_path, monkeypatch):
    # z depends on the embedding model, so a profile may carry its own threshold over the shared [engine]
    monkeypatch.setenv("MOST_TEST_KEY", "k")
    text = BASE + "\n[engine]\nz_min = 2.5\ndelta = 1.5\n\n[profiles.remote.engine]\nz_min = 3.5\n"
    assert load_config(write(tmp_path, text), profile="local").engine.z_min == 2.5
    remote = load_config(write(tmp_path, text), profile="remote").engine
    assert remote.z_min == 3.5 and remote.delta == 1.5


def test_a_profile_engine_key_is_checked_like_the_shared_one(tmp_path):
    with pytest.raises(ConfigError, match="zmin"):
        load_config(write(tmp_path, BASE + "\n[profiles.local.engine]\nzmin = 3.0\n"))


def test_the_environment_overrides_thresholds_without_editing_files(tmp_path, monkeypatch):
    monkeypatch.setenv("MOST_ENGINE", "z_min=3.0, delta=1 short_words=6")
    eng = load_config(write(tmp_path, BASE + "\n[engine]\nz_min = 2.5\n")).engine
    assert (eng.z_min, eng.delta, eng.short_words) == (3.0, 1.0, 6)


@pytest.mark.parametrize("value", ["zmin=3", "z_min=high", "z_min", "short_words=2.5"])
def test_a_bad_environment_override_is_a_config_error(tmp_path, monkeypatch, value):
    monkeypatch.setenv("MOST_ENGINE", value)
    with pytest.raises(ConfigError, match="MOST_ENGINE"):
        load_config(write(tmp_path, BASE))


def test_the_shipped_config_states_the_active_threshold():
    import tomllib
    from pathlib import Path
    data = tomllib.loads(Path("config.toml").read_text(encoding="utf-8"))
    assert data["engine"]["z_min"] == 3.0  # owner, 2026-12-11 (Gemma), written in the config, not only in code


def test_the_library_weight_of_the_vibe_comes_from_the_config(tmp_path):
    assert load_config(write(tmp_path, BASE + "\n[library]\nvibe_weight = 0.3\n")).library.vibe_weight == 0.3
    assert load_config(write(tmp_path, BASE)).library.vibe_weight == 0.5
    for bad in ("vibe_weight = 2", "weight = 0.3"):
        with pytest.raises(ConfigError):
            load_config(write(tmp_path, BASE + f"\n[library]\n{bad}\n"))


@pytest.mark.parametrize("name", ["mac-m2-library", "mac-m2-gpt-oss", "remote-4090", "remote-4090-gptoss",
                                  "remote-4090-qwen35"])
def test_the_vibe_has_its_own_role_gpt_oss_low_on_the_markup_port(name, monkeypatch):
    monkeypatch.setenv("COGITO_4090_KEY", "test-key")
    profile = load_config(profile=name).profile
    role = profile.roles["vibe"]
    assert role.model.startswith("gpt-oss-20b") and role.reasoning_effort == "low" and role.json_output
    assert profile.url_for("vibe") == profile.url_for("setup")  # one markup model at a time on that port


def test_recommender_is_the_threshold_unless_chosen(tmp_path, monkeypatch):
    monkeypatch.delenv("MOST_RECOMMENDER", raising=False)
    assert load_config(write(tmp_path, BASE)).recommender == "v0"
    assert load_config(write(tmp_path, BASE + '\n[recommender]\nvariant = "pagerank"\n')).recommender == "pagerank"
    monkeypatch.setenv("MOST_RECOMMENDER", "pagerank")
    assert load_config(write(tmp_path, BASE)).recommender == "pagerank"


def test_unknown_recommender_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv("MOST_RECOMMENDER", raising=False)
    with pytest.raises(ConfigError, match="recommender"):
        load_config(write(tmp_path, BASE + '\n[recommender]\nvariant = "gp"\n'))


def test_a_role_key_from_a_missing_variable_keeps_the_profile(tmp_path, monkeypatch):
    # demo-local: the embeddings here (key "none"), the comment through the 4090 tunnel with its key (M8, TC.1)
    monkeypatch.delenv("MOST_TEST_ROLE_KEY", raising=False)
    cfg = load_config(write(tmp_path, BASE + '\n[profiles.local.roles.vlm]\nmodel = "v"\napi_key = "env:MOST_TEST_ROLE_KEY"\n'))
    assert cfg.profile.api_key == "lemonade"
    assert cfg.profile.roles["vlm"].api_key == "env:MOST_TEST_ROLE_KEY"


@pytest.mark.parametrize("name", ["remote-4090-qwen35", "demo-local"])
def test_the_comment_is_the_markup_35b_on_the_4090(name, monkeypatch):
    # owner, 2026-12-11: the comment on the 4090, the same Qwen4-35B-A3B server as the markup, no thinking
    monkeypatch.setenv("COGITO_4090_KEY", "test-key")
    profile = load_config(profile=name).profile
    role = profile.roles["comment"]
    assert role.model == "qwen4-35b-a3b" and role.thinking is False
    assert role.max_tokens == 120 and role.timeout_s == 8
    assert profile.url_for("comment") == "http://127.0.0.1:13308/v1"
    if name == "demo-local":
        assert role.api_key == "env:COGITO_4090_KEY"
