# Deploying JobPilot

## Next.js + FastAPI (Docker Compose)

```bash
docker compose up --build
```

Open <http://localhost:3000>. The key is read from `.env`, and the tracker is saved in `data/`.
Both ports are bound to this computer only, because the app has no login: anyone who can reach it
can read the tracker and use your key. For a public demo, set `JOBPILOT_DB=:memory:` (each browser
gets its own temporary tracker) and leave `GEMINI_API_KEY` unset (visitors paste their own).

The rest of this page is about the Streamlit version.

The app is a single Docker image (see `Dockerfile`). It needs one secret: `GEMINI_API_KEY`.

## Hugging Face Spaces

1. Create a new Space at <https://huggingface.co/new-space>, choose **Docker** → **Blank**.
2. In the Space's **Settings → Variables and secrets**, add a secret `GEMINI_API_KEY`.
   (If you leave it out, visitors can paste their own key in the sidebar instead.)
3. Push this repo to the Space. The Space's `README.md` must start with this header
   (add it in the Space repo only, so the GitHub README stays clean):

   ```yaml
   ---
   title: JobPilot
   emoji: 🧭
   colorFrom: blue
   colorTo: indigo
   sdk: docker
   app_port: 8501
   pinned: false
   ---
   ```

   ```bash
   git remote add space https://huggingface.co/spaces/<your-username>/jobpilot
   git push space main
   ```

4. The Space builds the image and starts the app (a few minutes the first time).

### Things to know

- **The tracker is private and temporary on Spaces.** The image sets `JOBPILOT_DB=:memory:`, so each
  browser session gets its own tracker, gone when the tab closes. Visitors never see each other's
  applications. For real use run it locally. Don't point `JOBPILOT_DB` at a file on a public
  Space: every visitor would share it.
- **Shared key = shared quota.** If you set `GEMINI_API_KEY` as a secret, every visitor uses your
  free-tier quota (about 5 requests/min). For a public demo, consider leaving it unset.
- **Resumes go to Gemini.** Anything uploaded is sent to Google's API for parsing. Don't invite
  others to upload real resumes to your Space without telling them.

## Local Docker

```bash
docker build -t jobpilot .
docker run -p 8501:8501 -e GEMINI_API_KEY=your-key -v "$PWD/data:/data" -e JOBPILOT_DB=/data/jobpilot.db jobpilot
```

The `-v` mount keeps the tracker database between runs. Open <http://localhost:8501>.
