"""The package works outside the checkout (docs/bugs.md #56, #57): eval defaults name case sets that exist, and the
wheel carries the default config, the neutral posts, the built hub and the case sets."""
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_eval_defaults_name_case_sets_that_exist():
    from most.__main__ import DEFAULT_CASES, DEFAULT_LIBRARY_CASES
    from most.eval.cases import load_cases
    assert DEFAULT_CASES.is_file() and DEFAULT_LIBRARY_CASES.is_file()
    cases = load_cases(DEFAULT_CASES)
    assert len(cases) >= 50 and {c.expect for c in cases} >= {"none"} and any(c.expect != "none" for c in cases)


def test_a_resource_is_the_checkouts_file_else_the_packaged_copy(tmp_path):
    from most.resources import resolve
    checkout, package = tmp_path / "repo", tmp_path / "site" / "most"
    (checkout / "data").mkdir(parents=True)
    (package / "_data").mkdir(parents=True)
    (package / "_data" / "neutral.txt").write_text("packaged", encoding="utf-8")
    assert resolve(checkout, package, "data/neutral.txt", "neutral.txt") == package / "_data" / "neutral.txt"
    (checkout / "data" / "neutral.txt").write_text("checkout", encoding="utf-8")
    assert resolve(checkout, package, "data/neutral.txt", "neutral.txt") == checkout / "data" / "neutral.txt"


def test_cli_eval_cases_runs_without_a_file(data_dir, tmp_path, monkeypatch, capsys):
    from most.__main__ import main
    from tests.unit import pdf_factory
    monkeypatch.setenv("MOST_PROFILE", "fake")
    assert main(["ingest", str(pdf_factory.with_toc(tmp_path / "c.pdf")), "--subject", "C"]) == 0
    capsys.readouterr()
    assert main(["eval", "cases"]) == 0
    assert "false" in capsys.readouterr().out.lower()


@pytest.mark.slow
def test_the_wheel_runs_outside_the_checkout(tmp_path):
    """uv build offline, the wheel alone in its own folder; needs a built hub (npm --prefix hub run build)."""
    assert (ROOT / "hub" / "dist" / "index.html").is_file(), "build the hub first"
    out = tmp_path / "dist"
    subprocess.run(["uv", "build", "--wheel", "--offline", "--out-dir", str(out)], cwd=ROOT, check=True,
                   capture_output=True)
    wheel = next(out.glob("*.whl"))
    names = set(zipfile.ZipFile(wheel).namelist())
    for need in ("most/_data/config.toml", "most/_data/neutral_posts.en.txt", "most/_data/hub/index.html",
                 "most/_data/golden/cases.toml", "most/_data/golden/openstax_cs.toml"):
        assert need in names, need
    # The wheel alone, without its dependencies (no network): they come from this environment, the package from
    # the target folder (PYTHONPATH comes before the checkout's editable install).
    target = tmp_path / "site"
    subprocess.run(["uv", "pip", "install", "--offline", "--no-deps", "--target", str(target), str(wheel)], check=True,
                   capture_output=True)
    env = {**os.environ, "MOST_PROFILE": "fake", "MOST_DATA_DIR": str(tmp_path / "data"), "PYTHONPATH": str(target)}
    env.pop("MOST_CONFIG", None)
    work = tmp_path / "elsewhere"
    work.mkdir()
    py = sys.executable
    check = subprocess.run([py, "-m", "most", "check"], cwd=work, env=env, capture_output=True, text=True)
    assert check.returncode == 0, check.stderr
    probe = subprocess.run([py, "-c", "import most; from most.library.background import load_neutral_posts; "
                            "from most.api.app import HUB_DIST; from most.__main__ import DEFAULT_CASES; "
                            "print(most.__file__.startswith(%r), len(load_neutral_posts()), "
                            "(HUB_DIST / 'index.html').is_file(), DEFAULT_CASES.is_file())" % str(target)],
                           cwd=work, env=env, capture_output=True, text=True)
    assert probe.returncode == 0, probe.stderr
    from_wheel, count, hub, cases = probe.stdout.split()
    assert from_wheel == "True" and int(count) >= 100 and hub == "True" and cases == "True"
