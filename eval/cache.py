"""Disk cache for LLM calls, so the eval can be stopped and re-run for free.

Gemini's free tier allows ~5 requests/min, so a full eval takes a while and can
hit daily limits. Every response is saved (keyed by model + prompt + settings)
the moment it arrives; re-running replays cached answers and only calls the API
for what's missing. Each entry also keeps its tokens and latency, so cost/speed
metrics stay correct on a replay.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path

from jobpilot.llm.client import LLMClient, LLMResponse


@dataclass
class CallRecord:
    cached: bool
    input_tokens: int
    output_tokens: int
    seconds: float  # original latency, even when replayed from cache


class CachedClient(LLMClient):
    def __init__(self, inner: LLMClient, path: str | Path | None) -> None:
        super().__init__(inner.model, inner.max_retries)
        self.inner = inner
        self.path = Path(path) if path else None
        self.records: list[CallRecord] = []
        self._cache: dict[str, dict] = {}
        if self.path and self.path.exists():
            self._cache = json.loads(self.path.read_text(encoding="utf-8"))

    def _key(self, prompt: str, system: str | None, json_mode: bool, temperature: float) -> str:
        raw = json.dumps([self.model, system, json_mode, temperature, prompt])
        return hashlib.sha256(raw.encode()).hexdigest()

    def _generate(self, prompt: str, *, system: str | None, json_mode: bool, temperature: float) -> LLMResponse:
        key = self._key(prompt, system, json_mode, temperature)
        if key in self._cache:
            e = self._cache[key]
            self.records.append(CallRecord(True, e["input_tokens"], e["output_tokens"], e["seconds"]))
            return LLMResponse(e["text"], e["input_tokens"], e["output_tokens"])

        start = time.perf_counter()
        resp = self.inner._generate(prompt, system=system, json_mode=json_mode, temperature=temperature)
        seconds = time.perf_counter() - start
        self.records.append(CallRecord(False, resp.input_tokens, resp.output_tokens, seconds))

        self._cache[key] = {
            "text": resp.text,
            "input_tokens": resp.input_tokens,
            "output_tokens": resp.output_tokens,
            "seconds": round(seconds, 3),
        }
        if self.path:  # save after every call so a crash or rate-limit loses nothing
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self._cache), encoding="utf-8")
        return resp
