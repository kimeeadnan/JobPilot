"""F2: resume PDF/text -> ResumeProfile."""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader

from jobpilot.llm import prompts
from jobpilot.llm.client import LLMClient, get_client
from jobpilot.schemas import ResumeProfile

MIN_RESUME_CHARS = 100


def extract_text(path: str | Path) -> str:
    """Read a resume file (.pdf, .txt or .md) as plain text."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Resume not found: {path}")

    if path.suffix.lower() == ".pdf":
        reader = PdfReader(path)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    elif path.suffix.lower() in {".txt", ".md"}:
        text = path.read_text(encoding="utf-8")
    else:
        raise ValueError(f"Unsupported resume format {path.suffix!r}. Use .pdf, .txt or .md.")

    if len(text.strip()) < MIN_RESUME_CHARS:
        # Usually a scanned/image PDF: no text layer, so recruiters' systems can't read it either.
        raise ValueError(
            f"Could only extract {len(text.strip())} characters from {path.name}. "
            "Is it a scanned image? Export it as a text-based PDF."
        )
    return text


def parse_resume_text(resume_text: str, client: LLMClient | None = None) -> ResumeProfile:
    """Extract structured fields from resume text."""
    resume_text = resume_text.strip()
    if len(resume_text) < MIN_RESUME_CHARS:
        raise ValueError(f"Resume text is too short ({len(resume_text)} chars).")

    client = client or get_client()
    return client.structured(
        prompts.RESUME_PARSER_USER.format(resume_text=resume_text),
        ResumeProfile,
        system=prompts.RESUME_PARSER_SYSTEM,
    )


def parse_resume(path: str | Path, client: LLMClient | None = None) -> ResumeProfile:
    """Read a resume file and parse it."""
    return parse_resume_text(extract_text(path), client)
