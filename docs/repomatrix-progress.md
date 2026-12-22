# RepoMatrix.ai progress tracker

Statuses: `NOT STARTED` · `IN PROGRESS` · `BLOCKED` · `NEEDS VERIFICATION` · `COMPLETED`

A task is only `COMPLETED` once it is implemented **and** verified.

## Order of work

The roadmap has six phases. The approved order moves some safety work ahead of
deployment, because a public URL lets anyone spend the project's API quota.

| Group | Contents | Status |
|---|---|---|
| 1. Works locally | Model replacement, tasks 1 and 2, pytest setup, remove invented stats | COMPLETED (not pushed) |
| 2. Safe to expose | XSS, false execution success, tasks 8, 12, 13, 14, 16, 18 | NOT STARTED |
| 3. Deploy | Tasks 3, 4, 5, 6, 7 | NOT STARTED |
| 4. Finish | Tasks 9, 10, 11, 15, 17, then phases 4 and 5 | NOT STARTED |

## Phase 1: Make it work and get it live

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 1 | Relative `/api/...` URLs | COMPLETED | `frontend/index.html`, `backend/app.py` | All 3 replaced; test guards against `localhost`; all modes run in the browser. Flask now serves the page at `/` locally |
| 2 | Pin `requirements.txt` | COMPLETED | `requirements.txt`, `requirements-dev.txt`, `start.bat` | Clean Python 3.12 environment; `pip check` clean; every pin has a Linux wheel. Render must use Python 3.12 (task 3) |
| 3 | Redeploy backend on Render | NOT STARTED | | Configured URL returned 404 `no-server` on 2026-12-22 |
| 4 | Point `vercel.json` at the real backend, redeploy | BLOCKED | | Needs task 3. Also check `build_command`; Vercel documents `buildCommand` |
| 5 | Test `/api/health` and each mode live | BLOCKED | | Needs tasks 3 and 4 |
| 6 | Cold-start loading message | NOT STARTED | | |
| 7 | Live link in README, then resume | BLOCKED | | Needs task 5 |

## Phase 2: Fix the bugs

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 8 | Strip every `+`; run Python files only | NOT STARTED | | Bug reproduced offline |
| 9 | PR commit URLs, GitLab subgroups | NOT STARTED | | Bug reproduced offline. Also: `github.com/...` without `https://` fails |
| 10 | GitLab additions/deletions | NOT STARTED | | Bug reproduced: counted 1 instead of 2 |
| 11 | `issue.repository` extra API calls | NOT STARTED | | Use `repository_url`. Baseline: one live search took 9.5s |
| 12 | Validate request bodies | NOT STARTED | | Reproduced: `null`, list, non-string URL give a 500 |
| 13 | Timeouts on `requests.get` | NOT STARTED | | Both GitLab calls lack one |
| 14 | Friendly errors, server-side logging | NOT STARTED | | Routes return raw `str(e)` |
| 15 | Check `CONCEPT_VIDEOS` | IN PROGRESS | | All 6 exist; 5 name the wrong channel and 1 has the wrong title. Durations unchecked |

## Phase 3: Protect the keys

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 16 | Flask-Limiter | NOT STARTED | | Must identify real visitor IPs behind the Vercel proxy |
| 17 | Cache repeat commits | NOT STARTED | | |
| 18 | Restrict CORS | NOT STARTED | | Any origin is currently allowed |
| 19 | Scan repo and history for tokens | COMPLETED | | 2026-12-22: all blobs in history plus one unreferenced commit scanned; no real secrets found; `.env` never committed |

## Phase 4: Show good engineering

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 20 | pytest suite | IN PROGRESS | `backend/tests/` | 12 tests: Groq parser and client, frontend URLs, health, issue finder. Network is blocked in tests. Still to do: URL parsing, commit and guide endpoints |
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
| E2B failures shown as successes (`execution.error` ignored) | 2 | NOT STARTED |
| XSS: unescaped AI text, errors, URLs; `escapeHtml` ignores quotes | 2 | NOT STARTED |
| Make sure visitors can only reach public repositories | 2 | IN PROGRESS |
| Missing Tavily key stops the whole app from starting | 2 | NOT STARTED |
| gunicorn's 30s default timeout may kill slow requests | 3 | NOT STARTED |
| "Try" links fill in a URL with no commit SHA | 4 | NOT STARTED |

## Deployment status

Not deployed.

## Manual actions for the project owner

- [ ] Review the API credentials
- [ ] Add `E2B_API_KEY` to `backend/.env` (needed for Run Code)
- [ ] Render and Vercel sign-in, and entering keys there
- [ ] Label the evaluation commits
- [ ] Record the walkthrough video

## Decisions

- **2026-12-22:** Safety fixes go before deployment.
- **2026-12-22:** The Groq model is set by `GROQ_MODEL` (default `openai/gpt-oss-120b`), because Groq retires models regularly.
- **2026-12-22:** Low reasoning effort with a 2,000-token limit. Hidden reasoning uses the token limit; with the old settings 1 of 4 trial answers was cut off, with the new settings 0 of 4.
- **2026-12-22:** Flask serves the page locally so that relative URLs work the same in development and production.

## Changelog

### 2026-12-22

- Audited all 32 tasks and created this tracker.
- Pinned dependencies.
- Replaced the retired Groq model and moved the parser into its own testable function.
- Switched the frontend to relative API URLs.
- Removed the invented homepage statistics.
- Fixed the issue finder, which had never returned results.
- Added the first 12 tests.
