# RepoMatrix.ai progress tracker

Statuses: `NOT STARTED` · `IN PROGRESS` · `BLOCKED` · `NEEDS VERIFICATION` · `COMPLETED`

A task is only `COMPLETED` once it is implemented **and** verified.

## Order of work

The roadmap has six phases. The approved order moves some safety work ahead of
deployment, because a public URL lets anyone spend the project's API quota.

| Group | Contents | Status |
|---|---|---|
| 1. Works locally | Model replacement, tasks 1 and 2, pytest setup, remove invented stats | COMPLETED (not pushed) |
| 2. Safe to expose | XSS, false execution success, tasks 8, 12, 13, 14, 16, 18 | COMPLETED locally (not pushed); tasks 16 and 18 need a production check |
| 3. Deploy | Tasks 3, 4, 5, 6, 7 | IN PROGRESS: local parts done, waiting for approval to push and deploy |
| 4. Finish | Tasks 9, 10, 11, 15, 17, then phases 4 and 5 | NOT STARTED |

## Phase 1: Make it work and get it live

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 1 | Relative `/api/...` URLs | COMPLETED | `frontend/index.html`, `backend/app.py` | All 3 replaced; test guards against `localhost`; all modes run in the browser. Flask now serves the page at `/` locally |
| 2 | Pin `requirements.txt` | COMPLETED | `requirements.txt`, `requirements-dev.txt`, `start.bat` | Clean Python 3.12 environment; `pip check` clean; every pin has a Linux wheel. Render must use Python 3.12 (task 3) |
| 3 | Redeploy backend on Render | BLOCKED | `Procfile`, `.python-version` | Needs approval to push, then Render sign-in. Python 3.12 is pinned; check the version in the build log. `repomatrix-backend.onrender.com` still returned 404 `no-server` on 2026-12-22 |
| 4 | Point `vercel.json` at the real backend, redeploy | BLOCKED | `frontend/vercel.json`, `frontend/.vercelignore` | Three invalid fields removed; the file now passes the official Vercel schema. The backend URL cannot be confirmed until task 3 creates the service |
| 5 | Test `/api/health` and each mode live | BLOCKED | | Needs tasks 3 and 4 |
| 6 | Cold-start loading message | NEEDS VERIFICATION | `frontend/index.html`, `frontend/tests/loading.test.js` | Works in the browser with a simulated 12s wake-up. Check against a real Render cold start |
| 7 | Live link in README, then resume | BLOCKED | | Needs task 5 |

## Phase 2: Fix the bugs

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 8 | Strip every `+`; run Python files only | COMPLETED | `app.py`, `test_sandbox.py` | Tested offline and in a real E2B sandbox. Runs all added lines of the first two Python files |
| 9 | PR commit URLs, GitLab subgroups | NOT STARTED | | Bug reproduced offline. Also: `github.com/...` without `https://` fails |
| 10 | GitLab additions/deletions | NOT STARTED | | Bug reproduced: counted 1 instead of 2 |
| 11 | `issue.repository` extra API calls | NOT STARTED | | Use `repository_url`. Baseline: one live search took 9.5s |
| 12 | Validate request bodies | COMPLETED | `app.py`, `test_api_safety.py` | Bad bodies give 400, oversized ones 413. URLs, SHAs, concepts and languages are checked before any external call |
| 13 | Timeouts on `requests.get` | COMPLETED | `app.py`, `test_api_safety.py` | 15s for GitLab, GitHub and Tavily; 30s for Groq. PyGithub retries are off because they can sleep until a rate limit resets |
| 14 | Friendly errors, server-side logging | COMPLETED | `app.py`, `test_api_safety.py` | One set of error handlers. Seven failure types tested: details appear in the log and never in the response |
| 15 | Check `CONCEPT_VIDEOS` | IN PROGRESS | | All 6 exist; 5 name the wrong channel and 1 has the wrong title. Durations unchecked |

## Phase 3: Protect the keys

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 16 | Flask-Limiter | NEEDS VERIFICATION | `app.py`, `Procfile`, `test_limits.py` | Per visitor: 5 per minute and 20 per day. Everyone together: `DAILY_REQUEST_LIMIT` (100). Works locally. After deployment, set and check `TRUSTED_PROXY_COUNT` so that visitors are told apart |
| 17 | Cache repeat commits | NOT STARTED | | |
| 18 | Restrict CORS | NEEDS VERIFICATION | `app.py`, `test_limits.py` | No other site is allowed by default; `ALLOWED_ORIGINS` adds some. Check in production |
| 19 | Scan repo and history for tokens | COMPLETED | | 2026-12-22: all blobs in history plus one unreferenced commit scanned; no real secrets found; `.env` never committed |

## Phase 4: Show good engineering

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 20 | pytest suite | IN PROGRESS | `backend/tests/`, `frontend/tests/` | 77 Python tests and 11 JavaScript tests. Still to do: PR and subgroup URLs (task 9), successful commit and guide endpoints |
| 21 | GitHub Actions | NOT STARTED | | |
| 22 | Small, clear commits and PRs | IN PROGRESS | | Ongoing practice |
| 23 | Full README | NOT STARTED | | |
| 24 | Two-minute walkthrough video | BLOCKED | | Needs the live app; recorded by the project owner |

## Phase 5: Real verification

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 25 | Structured JSON claims | NOT STARTED | | |
| 26 | Label claims supported / contradicted / can't verify | NOT STARTED | | |
| 27 | Show labels in the frontend | NOT STARTED | | |
| 28 | 15–20 labelled commits, measured | NOT STARTED | | Label by hand before seeing system output |
| 29 | Resume bullet with the measured result | BLOCKED | | Needs task 28 |

## Phase 6: Job-specific extras

| # | Task | Status |
|---|---|---|
| 30 | Semantic issue matching | NOT STARTED |
| 31 | Route through Self-Healing LLM Gateway | BLOCKED (separate project) |
| 32 | Quiz or progress tracker in Git guide | NOT STARTED |

## Extra problems found in the audit

| Problem | Group | Status |
|---|---|---|
| Groq model `llama-3.3-70b-versatile` retired on 2026-08-16 | 1 | COMPLETED |
| Homepage statistics were invented | 1 | COMPLETED |
| Issue finder never returned results (`per_page` became a search qualifier) | 1 | COMPLETED |
| E2B failures shown as successes (`execution.error` ignored) | 2 | COMPLETED |
| XSS: unescaped AI text, errors, URLs; `escapeHtml` ignores quotes | 2 | COMPLETED |
| Make sure visitors can only reach public repositories | 2 | COMPLETED: private GitHub repos are refused, and GitLab is called without a token |
| Missing Tavily or Groq key stops the whole app from starting | 2 | COMPLETED |
| gunicorn's 30s default timeout may kill slow requests | 3 | NEEDS VERIFICATION: `Procfile` now uses 120s, one process, four threads |
| "Try" links fill in a URL with no commit SHA | 4 | NOT STARTED |

## Deployment status

Not deployed.

## Manual actions for the project owner

- [x] Review the API credentials
- [x] Add `E2B_API_KEY` to `backend/.env`
- [ ] Render and Vercel sign-in, and entering keys there
- [ ] Label the evaluation commits
- [ ] Record the walkthrough video

## Decisions

- **2026-12-22:** Safety fixes go before deployment.
- **2026-12-22:** The Groq model is set by `GROQ_MODEL` (default `openai/gpt-oss-120b`), because Groq retires models regularly.
- **2026-12-22:** Low reasoning effort with a 2,000-token limit. Hidden reasoning uses the token limit; with the old settings 1 of 4 trial answers was cut off, with the new settings 0 of 4.
- **2026-12-22:** Flask serves the page locally so that relative URLs work the same in development and production.
- **2026-12-22:** GitLab is called without a token, so only public projects can be read.
- **2026-12-22:** Sandboxes run without internet access. Checked against an open sandbox: no data gets out.
- **2026-12-22:** Rate limits are kept in memory, so the server must run as one process. They reset when it restarts. The daily total exists because limits per visitor can be avoided by changing address.
- **2026-12-22:** "Execution proof" is now called "code execution". Running loose added lines does not prove a commit works.
- **2026-12-22:** The page pings `/api/health` when it opens and with each request. This wakes the server early, and the wake-up notice only appears if the ping takes longer than 4 seconds.

## Changelog

### 2026-12-22

- Audited all 32 tasks and created this tracker.
- Pinned dependencies.
- Replaced the retired Groq model and moved the parser into its own testable function.
- Switched the frontend to relative API URLs.
- Removed the invented homepage statistics.
- Fixed the issue finder, which had never returned results.
- Added the first 12 tests.

Group 2:

- Added request validation, friendly errors with server-side logging, and timeouts.
- Refused private repositories and stopped using the GitLab token.
- Fixed sandbox crashes being reported as successes; only Python files run now.
- Escaped all API data in the page and blocked unsafe links.
- Added rate limits, a daily total and an allowlist for other websites.

Group 3, local parts:

- Added a notice for slow server wake-ups and replaced the developer-only connection error.
- Fixed `vercel.json` and stopped the frontend tests from being published.
- Pinned Python 3.12 for Render.
