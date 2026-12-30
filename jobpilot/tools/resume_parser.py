"""F2: resume PDF/text -> ResumeProfile."""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader

from jobpilot.llm import prompts
from jobpilot.llm.client import LLMClient, get_client
from jobpilot.schemas import ResumeProfile

MIN_RESUME_CHARS = 100


def read_text_file(path: Path) -> str:
    """UTF-8 (with or without BOM), else Windows-1252, which older Notepad/Word exports use."""
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def extract_text(path: str | Path) -> str:
    """Read a resume file (.pdf, .txt or .md) as plain text."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Resume not found: {path}")

    if path.suffix.lower() == ".pdf":
        try:
            text = "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
        except Exception as err:  # noqa: BLE001 - pypdf raises many types on damaged or locked files
            raise ValueError(
                f"Could not read {path.name}: it looks damaged or password-protected. Export it again as a normal PDF."
            ) from err
    elif path.suffix.lower() in {".txt", ".md"}:
        text = read_text_file(path)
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
