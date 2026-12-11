"""Tests for resume_parser."""

import pytest

from jobpilot.tools.resume_parser import extract_text, parse_resume
from tests.conftest import RESUME_JSON, RESUME_TEXT, FakeClient


def test_extract_txt(tmp_path):
    f = tmp_path / "cv.txt"
    f.write_text(RESUME_TEXT)
    assert "Ali bin Abu" in extract_text(f)


def test_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        extract_text(tmp_path / "nope.pdf")


def test_unsupported_format(tmp_path):
    f = tmp_path / "cv.docx"
    f.write_text(RESUME_TEXT)
    with pytest.raises(ValueError, match="Unsupported"):
        extract_text(f)


def test_too_little_text(tmp_path):
    f = tmp_path / "cv.md"
    f.write_text("Ali")
    with pytest.raises(ValueError, match="scanned"):
        extract_text(f)


def test_parse_resume(tmp_path):
    f = tmp_path / "cv.md"
    f.write_text(RESUME_TEXT)
    client = FakeClient([RESUME_JSON])

    profile = parse_resume(f, client)
    assert profile.name == "Ali bin Abu"
    assert profile.years_experience == 0.5
    assert "Universiti Malaya" in client.prompts[0]
