"""Quick manual test: paste a job description, get structured JSON back."""

from jobpilot.llm import prompts
from jobpilot.llm.client import get_client
from jobpilot.schemas import JobPosting

print("Paste a job description, then press Ctrl+D on a new line:\n")
jd = open(0).read()

client = get_client()
job = client.structured(prompts.JD_PARSER_USER.format(jd_text=jd), JobPosting, system=prompts.JD_PARSER_SYSTEM)

print(job.model_dump_json(indent=2))
print(client.usage)
