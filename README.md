# RepoMatrix.ai - Deployment Guide

## Overview

RepoMatrix.ai explains WHY code was written in any GitHub or GitLab commit.

## Features

- **Commit Analyzer**: Paste any commit URL and get AI-powered explanations
- **Git Guide**: Learn git concepts through real repository examples
- **Issue Finder**: Discover good first issues to contribute to

## Local Development

### Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Then open http://localhost:5000. Flask serves the frontend too, so there is nothing else
to start. Opening `frontend/index.html` directly as a file does not work, because the page
calls the API with relative URLs. On Windows, `start.bat` does all of these steps.

### Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
cd ..
node --test "frontend/tests/*.test.js"
```

The tests use dummy keys and never call the real services, so they cost nothing to run.

## Deployment

### Backend - Render

1. Create a new Web Service on [Render](https://render.com)
2. Connect your GitHub repository
3. Set:
   - **Root Directory**: `backend`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 120`
4. Add environment variables:
   - `GITHUB_TOKEN`
   - `GROQ_API_KEY`
   - `TAVILY_API_KEY`
   - `E2B_API_KEY` (optional, for code execution)
   - `ORIGIN_SECRET` (see [Shared secret](#shared-secret))
5. Set the **Health Check Path** to `/api/health`

Render reads the Python version from `.python-version`. The other optional settings are
described in `backend/.env.example`.

### Frontend - Vercel

1. Create a new project on [Vercel](https://vercel.com)
2. Import your repository
3. Set:
   - **Framework Preset**: `Other`
   - **Root Directory**: `frontend`
   - **Build Command**: (leave empty)
   - **Output Directory**: (leave empty)
4. Check that `dest` in `frontend/vercel.json` is your own Render URL. Vercel uses it
   to forward `/api` requests to the backend.
5. Add the environment variable `ORIGIN_SECRET`, with the same value as on Render

### Shared secret

The Render address is public, so the backend only accepts API requests that carry a secret
header, `X-Origin-Secret`. Vercel adds it on its servers, so browsers never see it. Only
`/api/health` works without it, for Render's health check.

Generate a value and copy it to the clipboard without showing it (PowerShell):

```powershell
python -c "import secrets; print(secrets.token_hex(32))" | Set-Clipboard
```

Save it as `ORIGIN_SECRET` on Render and on Vercel, and nowhere else. On Render, the backend
refuses all API requests until it is set. To change it, update both and redeploy both.

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/commit` | POST | Analyze a commit URL |
| `/api/execute` | POST | Execute code from a commit |
| `/api/git-guide` | POST | Get git concept explanations |
| `/api/issues` | GET | Find good first issues |
| `/api/health` | GET | Server health check |

## Environment Variables

Create a `.env` file in the backend directory:

```env
GITHUB_TOKEN=your_github_token
GROQ_API_KEY=your_groq_key
TAVILY_API_KEY=your_tavily_key
E2B_API_KEY=your_e2b_key
GROQ_MODEL=openai/gpt-oss-120b
GROQ_REASONING_EFFORT=low
```

## Usage limits

The defaults keep the app inside the free Groq and Tavily plans:

- Each visitor: 5 requests a minute and 20 a day.
- Everyone together, per day: 15 new analyses, 30 new guides and 15 code runs.
- Results are remembered for 24 hours, so repeat requests are fast and use no AI or search quota.
  The app first checks that the exact commit is still public in the same repository, and shows
  nothing if it cannot check.
- Very large commits are shortened, and the page says so.

The counts and remembered results are kept in memory. They are lost when the server restarts,
and Render's free plan restarts it after 15 idle minutes. The daily numbers are therefore a
strong brake, not a guarantee. The quotas set by Groq, Tavily and E2B are the final limit.

## Tech Stack

- **Frontend**: HTML, CSS, Vanilla JS
- **Backend**: Python, Flask
- **AI**: Groq (`openai/gpt-oss-120b` by default, set with `GROQ_MODEL`)
- **Search**: Tavily API
- **Code Execution**: E2B Sandbox
