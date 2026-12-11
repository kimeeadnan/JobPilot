"""Tests for the CLI, using the fake LLM client."""

import json

import pytest

from jobpilot.cli import main
from tests.conftest import JD_TEXT, JOB_JSON, RESUME_JSON, RESUME_TEXT, FakeClient


@pytest.fixture
def files(tmp_path):
    jd = tmp_path / "jd.txt"
    jd.write_text(JD_TEXT)
    cv = tmp_path / "cv.txt"
    cv.write_text(RESUME_TEXT)
    return str(jd), str(cv)


def _match_client():
    return FakeClient(
        [JOB_JSON, RESUME_JSON, {"matches": [{"jd_skill": "PyTorch", "resume_skill": "torch"}]}, "Decent fit."]
    )


def test_match_report(files, capsys):
    assert main(["match", *files], client=_match_client()) == 0
    out, err = capsys.readouterr()
    assert "Junior AI Engineer" in out
    assert "Score: 50/100" in out
    assert "Missing: Docker, AWS" in out
    assert "Decent fit." in out
    assert "4 LLM calls" in err


def test_match_json(files, capsys):
    assert main(["match", *files, "--json"], client=_match_client()) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["score"] == 50


def test_parse_jd_from_stdin(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin.read", lambda: JD_TEXT)
    assert main(["parse-jd", "-"], client=FakeClient([JOB_JSON])) == 0
    assert json.loads(capsys.readouterr().out)["company"] == "Acme Sdn Bhd"


def test_missing_file_is_clean_error(tmp_path, capsys):
    assert main(["parse-resume", str(tmp_path / "nope.pdf")], client=FakeClient([])) == 1
    assert "Error: Resume not found" in capsys.readouterr().err
