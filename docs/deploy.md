# Deploying JobPilot

Two containers: the FastAPI backend (`Dockerfile`) and the Next.js UI (`web/Dockerfile`).

```bash
docker compose up --build
```

Open <http://localhost:3000>. The key is read from `.env`, and the tracker is saved in `data/`.

## Before you put it online

- **There is no login.** Anyone who can reach the app can read the tracker and use your key, so
  `docker-compose.yml` only opens it to this computer.
- **For a public demo**, set `JOBPILOT_DB` to `":memory:"` in `docker-compose.yml` (each browser gets
  its own temporary tracker) and leave `GEMINI_API_KEY` unset (visitors paste their own).
- **Resumes go to Gemini.** Anything uploaded is sent to Google's API. Tell visitors before they
  upload a real resume.
- **Hosting:** use a host that runs two containers. Only the web one needs a public address; set its
  `API_URL` to the API's private address.
