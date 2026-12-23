# RepoMatrix.ai progress tracker

Statuses: `NOT STARTED` · `IN PROGRESS` · `BLOCKED` · `NEEDS VERIFICATION` · `COMPLETED`

A task is only `COMPLETED` once it is implemented **and** verified.

## Order of work

The roadmap has six phases. The approved order moves some safety work ahead of
deployment, because a public URL lets anyone spend the project's API quota.

| Group | Contents | Status |
|---|---|---|
| 1. Works locally | Model replacement, tasks 1 and 2, pytest setup, remove invented stats | COMPLETED (merged in PR #2) |
| 2. Safe to expose | XSS, false execution success, tasks 8, 12, 13, 14, 16, 18 | COMPLETED (merged in PR #2); tasks 16 and 18 need a production check |
| 3. Deploy | Tasks 3, 4, 5, 6, 7 | IN PROGRESS: Vercel only. The code is merged (PR #4). Limit improvements are on `fix/visitor-analysis-limit`, waiting for approval to push |
| 4. Finish | Tasks 9, 10, 11, 15, 17, then phases 4 and 5 | NOT STARTED |

## Phase 1: Make it work and get it live

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 1 | Relative `/api/...` URLs | COMPLETED | `backend/public/index.html`, `backend/app.py` | All 3 replaced; test guards against `localhost`; all modes run in the browser. Flask now serves the page at `/` locally |
| 2 | Pin `requirements.txt` | COMPLETED | `requirements.txt`, `requirements-dev.txt`, `start.bat` | Clean Python 3.12 environment; `pip check` clean; every pin has a Linux wheel. Vercel reads the version from `backend/.python-version` |
| 3 | Deploy the backend on Vercel | BLOCKED | `backend/vercel.json`, `backend/.python-version` | Needs Vercel and Upstash set up by the owner, then live checks. A local build with Vercel's own tool succeeded with Python 3.12 |
| 4 | Deploy the page with the backend | BLOCKED | `backend/public/index.html` | Same project as task 3, so there is no separate backend URL any more |
| 5 | Test `/api/health` and each mode live | BLOCKED | | Needs tasks 3 and 4 |
| 6 | Cold-start loading message | NEEDS VERIFICATION | `backend/public/index.html`, `backend/tests/frontend/loading.test.js` | Reworded: Vercel starts in seconds, not a minute. Check on the live site |
| 7 | Live link in README, then resume | BLOCKED | | Needs task 5 |

## Phase 2: Fix the bugs

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 8 | Strip every `+`; run Python files only | COMPLETED | `app.py`, `test_sandbox.py` | Each of the first two Python files runs as its own process. Tested in real E2B sandboxes, including hostile code |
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
| 16 | Flask-Limiter | NEEDS VERIFICATION | `app.py`, `test_limits.py`, `test_quota.py`, `test_redis.py`, `test_vercel.py` | Per visitor: 5 a minute, 20 a day, of which 5 can be new analyses. Together per day: 15 analyses, 30 guides, 15 code runs. Counted in Redis; exact with three servers competing. Check on the live site |
| 17 | Cache repeat commits | COMPLETED | `app.py`, `test_quota.py` | Last 50 results kept in memory for 24 hours. A saved result is only shown after checking that the exact commit is still public in the same repository (`test_cache_privacy.py`). Live: about 4s the first time, about 1s after that |
| 18 | Restrict CORS | NEEDS VERIFICATION | `app.py`, `test_limits.py` | No other site is allowed by default; `ALLOWED_ORIGINS` adds some. Check in production |
| 19 | Scan repo and history for tokens | COMPLETED | | 2026-12-22: all blobs in history plus one unreferenced commit scanned; no real secrets found; `.env` never committed |

## Phase 4: Show good engineering

| # | Task | Status | Files | Verification / notes |
|---|---|---|---|---|
| 20 | pytest suite | IN PROGRESS | `backend/tests/` | 354 Python tests and 20 JavaScript tests. Still to do: PR and subgroup URLs (task 9) |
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
| gunicorn's 30s default timeout may kill slow requests | 3 | NOT NEEDED: Vercel runs Flask itself and allows 300s |
| "Try" links fill in a URL with no commit SHA | 4 | NOT STARTED |

## Review of PR #2 (2026-12-23)

| # | Severity | Finding | Status |
|---|---|---|---|
| 1 | High | Large commits were not limited | COMPLETED |
| 2 | High | The daily limit did not protect the quotas | COMPLETED: counted in Redis, shared by all servers |
| 3 | Medium | `TRUSTED_PROXY_COUNT` has no known value or test | COMPLETED: removed. No value could both tell visitors apart and resist faked headers, so it was replaced. On Vercel the visitor is `REMOTE_ADDR` |
| 4 | Medium | Missing answers and failed searches shown as findings | COMPLETED |
| 5 | Medium | Addresses without `https://` failed | COMPLETED |
| 6 | Medium | Sandbox results could be wrong or lost | COMPLETED |
| 7 | Medium | Sandbox output was not limited | COMPLETED |
| – | High | Saved results stayed visible after a repository became private, was replaced under the same name, or lost the commit (found before pushing the fixes) | COMPLETED |
| 8 | Medium | Issue finder is slow (task 11) and has no daily total | NOT STARTED |
| 9 | Medium | GitLab: first 20 files only, subgroups, line counts (tasks 9, 10) | NOT STARTED |
| 10 | Medium | A slow request can outlast Vercel's 120 seconds | COMPLETED: that limit applied to requests forwarded to Render. Functions may take 300s; the estimated worst case is about 240s |
| 11–17 | Low | Public-only issue search, clearer search errors, missing authors, settings checks, security headers, E2B in the test network block, videos and "Try" links | NOT STARTED |

## Deployment status

Not deployed.

## Manual actions for the project owner

- [x] Review the API credentials
- [x] Add `E2B_API_KEY` to `backend/.env`
- [ ] Vercel: import with Root Directory `backend`, add the keys (Production only) and connect Upstash Redis
- [x] `ORIGIN_SECRET` is not needed when Flask runs on Vercel
- [ ] Label the evaluation commits
- [ ] Record the walkthrough video

## Decisions

- **2026-12-22:** Safety fixes go before deployment.
- **2026-12-22:** The Groq model is set by `GROQ_MODEL` (default `openai/gpt-oss-120b`), because Groq retires models regularly.
- **2026-12-22:** Low reasoning effort with a 2,000-token limit. Hidden reasoning uses the token limit; with the old settings 1 of 4 trial answers was cut off, with the new settings 0 of 4.
- **2026-12-22:** Flask serves the page locally so that relative URLs work the same in development and production.
- **2026-12-22:** GitLab is called without a token, so only public projects can be read.
- **2026-12-22:** Sandboxes run without internet access. Checked against an open sandbox: no data gets out.
- **2026-12-23:** (Replaced: limits are now in Redis.) Limits and remembered results are kept in memory, so the server must run as one process and both are lost when it restarts, including after 15 idle minutes on Render's free plan. Redis would fix this but adds a service to run; revisit if the demo is abused.
- **2026-12-22:** "Execution proof" is now called "code execution". Running loose added lines does not prove a commit works.
- **2026-12-22:** The page pings `/api/health` when it opens and with each request. This wakes the server early, and the wake-up notice only appears if the ping takes longer than 4 seconds.
- **2026-12-23:** Daily allowances are counted just before paid work starts, so typos, missing commits and remembered results cost nothing. The defaults come from the free plans: Groq allows 100 requests a day and Tavily 1,000 credits a month.
- **2026-12-23:** An analysis makes two web searches instead of four. On two sample commits the results were as many or more.
- **2026-12-23:** Sandboxed files run with `python` instead of in a notebook session. This separates files, treats exit code 0 as success, and lets the output be cut before it leaves the sandbox.
- **2026-12-23:** Saved results are only shown after checking the permanent repository id and the full commit SHA. If the check fails or cannot be completed, nothing saved is shown. A repeat costs two GitHub requests or one GitLab request.
- **2026-12-23:** Git guides read their example commits fresh each time. Only the AI text is reused, and only for the same commits in the same repository.
- **2026-12-23:** (Only used if the backend runs on Render.) The backend only accepts API requests that carry a secret Vercel adds (`ORIGIN_SECRET`). On Render it refuses everything if the secret is missing, so a forgotten setting cannot leave it open. New routes are protected by default.
- **2026-12-23:** The visitor is the first address in `X-Forwarded-For`, read only after the secret is confirmed. Vercel documents overwriting that header and sending it to external backends, and later proxies add to the end. It does not document sending `X-Vercel-Forwarded-For` there, and Cloudflare strips `X-Real-IP`.
- **2026-12-23:** (Replaced by the standard Flask setup.) `vercel.json` uses `routes`, because that is where Vercel documents adding request headers.
- **2026-12-23:** Hosting moves from Render plus Vercel to Vercel alone, with the standard Flask setup. Vercel Services would have kept the folders unchanged, but it is in Beta, and one page does not need separate builds. This replaces the `routes` decision above.
- **2026-12-23:** Usage is counted in Redis, because Vercel can run several servers. Redis adds and checks in one step. If it is missing or fails, the API is off; it never falls back to memory. This replaces the in-memory decision above. Remembered results stay in memory.
- **2026-12-23:** Redis connections are always encrypted, and the server's certificate is checked. Upstash requires this. An Upstash address given as `redis://` is upgraded to `rediss://`; other unencrypted addresses are refused.
- **2026-12-23:** Each visitor gets 5 of the 15 daily analyses, because one visitor could use them all. The visitor is counted before the total, so someone over their own limit cannot use up the total.
- **2026-12-23:** A Redis connection that was idle for 10 seconds is replaced before use. Counts are never sent twice: after a lost reply, Redis may have counted already, so that request fails instead.
- **2026-12-23:** Secrets, including the Redis address, are only read in production or when started locally with `python app.py`. Preview deployments therefore cannot spend the quotas.
- **2026-12-23:** On Vercel the visitor is `REMOTE_ADDR`. Vercel's Python runtime lets a header named `X_Forwarded_For` overwrite `X-Forwarded-For`, but not `REMOTE_ADDR`.
- **2026-12-23:** The `ORIGIN_SECRET` check stays in the code but is not used on Vercel, where the backend has no second public address.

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

### 2026-12-23

Fixes from the review of PR #2:

- Limited how much of a large commit is loaded and sent to the AI.
- Stopped showing missing AI answers and failed searches as findings.
- Added remembered results and daily allowances that fit the free plans.
- Accepted addresses without `https://`.
- Ran sandboxed files separately and limited their output.
- Checked that the exact commit is still public in the same repository before showing a saved result.

Before deployment:

- Added a shared secret so that the Render address cannot be used directly, and removed `TRUSTED_PROXY_COUNT`.
- Counted requests by the visitor address that Vercel sends.
- Raised gunicorn to eight threads.

Moving to Vercel:

- Moved the page to `backend/public/` and the page tests to `backend/tests/frontend/`.
- Counted usage in Redis and switched the API off when it cannot be counted.
- Kept all secrets out of preview deployments.
- Removed gunicorn, the `Procfile` and the forwarding to Render.
- Explained in the README what the backend needs outside Vercel, and removed outdated Render notes from this tracker.
- Accepted both ways Upstash addresses can be written, always encrypted, and kept malformed addresses out of the logs.
- Limited each visitor to 5 new analyses a day, and replaced idle Redis connections before using them.
