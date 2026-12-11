"""Whether the hub may send the library's text (markup, index refresh) to a profile's servers is said by the profile
(`library_text`), not read from its name (docs/bugs.md #65): an SSH tunnel looks like this machine, so a profile that
tunnels to another one says so. Without the key: allowed only for servers on this machine, as before."""
import pytest
from fastapi.testclient import TestClient

from most.api.app import create_app
from most.config import ConfigError, load_config

PROFILE = """
[profiles.{name}]
base_url = "{url}"
api_key = "none"
{flag}
[profiles.{name}.roles.embed]
model = "e"
dimensions = 8

[profiles.{name}.roles.setup]
model = "s"
"""


def hub(tmp_path, monkeypatch, name="tunnel", url="http://127.0.0.1:1/v1", flag=""):
    path = tmp_path / f"{name}.toml"
    path.write_text(PROFILE.format(name=name, url=url, flag=flag))
    monkeypatch.setenv("MOST_CONFIG", str(path))
    monkeypatch.setenv("MOST_PROFILE", name)
    return TestClient(create_app())


def markup(client):
    return client.get("/api/capabilities").json()["markup"], client.get("/api/status").json()["setup"]["detail"]


def test_a_server_on_this_machine_gets_the_text_without_a_key(data_dir, tmp_path, monkeypatch):
    state, _ = markup(hub(tmp_path, monkeypatch))
    assert state == "offline"  # the hub would send it; the server just is not running here


def test_a_profile_that_says_no_keeps_the_text(data_dir, tmp_path, monkeypatch):
    state, detail = markup(hub(tmp_path, monkeypatch, flag="library_text = false"))
    assert state == "stub" and "library_text" in detail


def test_a_server_elsewhere_gets_it_only_when_the_profile_says_so(data_dir, tmp_path, monkeypatch):
    assert markup(hub(tmp_path, monkeypatch, name="far", url="http://10.0.0.9:1/v1"))[0] == "stub"
    assert markup(hub(tmp_path, monkeypatch, name="far2", url="http://10.0.0.9:1/v1",
                      flag="library_text = true"))[0] == "offline"


@pytest.mark.parametrize("flag", ["", "library_text = true", "library_text = false"])
def test_renaming_a_profile_changes_nothing(data_dir, tmp_path, monkeypatch, flag):
    # the audit's check (code review): remote-4090 was stub, the same settings under another name real
    named = markup(hub(tmp_path, monkeypatch, name="remote-4090", flag=flag))[0]
    other = markup(hub(tmp_path, monkeypatch, name="any-name", flag=flag))[0]
    assert named == other


def test_the_key_is_true_or_false(tmp_path, monkeypatch):
    path = tmp_path / "c.toml"
    path.write_text(PROFILE.format(name="p", url="http://127.0.0.1:1/v1", flag='library_text = "yes"'))
    with pytest.raises(ConfigError, match="library_text"):
        load_config(path, profile="p")


def test_the_4090_profiles_say_it_and_the_mac_ones_need_not(monkeypatch):
    # owner, 2026-12-10: scripts and textbooks go to the 4090 for markup; all three profiles tunnel to the same machine
    monkeypatch.setenv("COGITO_4090_KEY", "k")
    for name in ("remote-4090", "remote-4090-gptoss", "remote-4090-qwen35"):
        assert load_config(profile=name).profile.library_text is True
    assert load_config(profile="mac-m2-library").profile.library_text is None
