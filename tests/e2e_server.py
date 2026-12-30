"""The real API with a fake LLM, for the browser tests in web/e2e (started by Playwright).

Put FAIL in the job description to make the LLM fail.
"""

import time

from fastapi import Request

from jobpilot.api.main import app, llm_client
from jobpilot.llm.client import LLMError
from tests.conftest import RESUME_JSON, FakeClient
from tests.test_orchestrator import _full_client_without_resume


class SlowFake(FakeClient):
    def _generate(self, prompt, **kw):
        time.sleep(0.15)
        if "FAIL" in prompt:
            raise LLMError("Gemini quota used up.")
        return super()._generate(prompt, **kw)


def fake_llm(request: Request) -> FakeClient:
    client = SlowFake([RESUME_JSON])
    if request.url.path != "/api/resume":
        client.responses = _full_client_without_resume().responses
    return client


app.dependency_overrides[llm_client] = fake_llm
