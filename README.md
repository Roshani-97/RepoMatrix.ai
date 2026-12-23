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
to start. Opening `backend/public/index.html` directly as a file does not work, because the page
calls the API with relative URLs. On Windows, `start.bat` does all of these steps.

### Tests

```bash
cd backend
pip install -r requirements-dev.txt
pytest
node --test "tests/frontend/*.test.js"
```

The tests use dummy keys and never call the real services, so they cost nothing to run.

## Deployment (Vercel)

The page and the Flask backend are one Vercel project, using Vercel's standard Flask setup:

- `backend/public/index.html` is served as a static file.
- Every other address goes to Flask in `backend/app.py`.

1. Import the repository on [Vercel](https://vercel.com/new) and set **Root Directory** to `backend`.
   Vercel then finds Flask, `requirements.txt` and `.python-version` by itself.
2. Before deploying, add these environment variables as type **Secret**, for **Production only**:
   - `GROQ_API_KEY`
   - `GITHUB_TOKEN` (a classic token without any scopes)
   - `TAVILY_API_KEY`
   - `E2B_API_KEY` (optional, for running code)
3. Add **Upstash Redis** (free plan) from Vercel's Marketplace, also for Production only and in the
   same region as the functions. It adds `REDIS_URL` or `KV_URL`, which must start with `rediss://`.
4. Redeploy, because changes to variables only apply to new deployments.

The API stays switched off until Redis is connected. Preview deployments show the page, but their
API is always off, so they cannot use the production quotas.

### Running the backend somewhere else

If Flask runs on another host and Vercel forwards requests to it, that host has its own public
address. Set the same `ORIGIN_SECRET` on both, and let Vercel add it as the `X-Origin-Secret`
header. On Render the backend refuses API requests without it. Leave it unset for the setup above.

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

The counts are kept in Redis, so they are shared by all servers and survive restarts and
deployments. If Redis cannot be reached, requests are refused instead of running uncounted.
Visitors' IP addresses are stored there for up to a day, only for counting. When running locally
without Redis, counts are kept in memory.

Remembered results stay in each server's memory. A server that has not seen a commit analyzes it
again, which counts towards the daily total.

Upstash's free plan allows 500,000 commands a month. An analysis uses 3, a repeat 2 and a blocked
request 1. If that ever runs out, the API is refused until the next month.

## Tech Stack

- **Frontend**: HTML, CSS, Vanilla JS
- **Backend**: Python, Flask
- **AI**: Groq (`openai/gpt-oss-120b` by default, set with `GROQ_MODEL`)
- **Search**: Tavily API
- **Usage limits**: Redis (Upstash)
- **Hosting**: Vercel
- **Code Execution**: E2B Sandbox
