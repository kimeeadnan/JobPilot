# Deploying JobPilot

## On your own computer

`./dev.sh`, or with Docker: `docker compose up --build`. Open <http://localhost:3000>.
There is no login. The key is read from `.env` and the tracker is saved in `data/`. The app is only
reachable from this computer; keep it that way, because without accounts anyone who can open it can
read your tracker.

## Online, with accounts

Three free services: **Neon** (Postgres database), **Render** (API) and **Vercel** (website).
Put the first two in the same region, e.g. Singapore.

1. **Neon** (<https://neon.com>): create a project and copy its connection string. It starts with
   `postgresql://`. Treat it like a password.
2. **Render** (<https://render.com>): New → Web Service → this repo. Language **Docker**, plan **Free**,
   health check path `/api/health`. Environment variables:
   - `DATABASE_URL` = the Neon connection string (this turns accounts on)
   - `PORT` = `8000`

   Then open `https://<your-api>/api/config`. It should say `"accounts":true` and `"has_key":false`.
3. **Vercel** (<https://vercel.com>): Add New → Project → this repo. Root Directory `web`.
   Environment variable: `API_URL` = the Render address, without a `/` at the end.
4. Open the Vercel address and create your account.

Don't set `GEMINI_API_KEY` online: every visitor would use up your quota. Each person pastes their own
key, which stays in their browser tab.

### Good to know

- **Forgotten password:** there is no reset by email. You can set a new one from this repo:
  `DATABASE_URL='postgresql://...' python -m jobpilot reset-password someone@example.com`
- **Email addresses are not verified**, so an address on an account proves nothing about who owns it.
- **What is stored:** email, password hash and tracked applications. Resumes, letters and Gemini keys
  stay in the visitor's browser. Resume text is sent to Google Gemini to be read.
- **Run one API instance.** Guest trackers and login limits are kept in its memory, so they also reset
  when a free server goes to sleep. Accounts and saved applications don't.

## Testing on Postgres

```bash
TEST_DATABASE_URL='postgresql://...' pytest tests/test_accounts.py   # empties the tables first!
```
