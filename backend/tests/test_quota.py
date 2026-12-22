"""Daily allowances and the memory of recent results, which protect the API quotas."""
from unittest.mock import MagicMock

import pytest

import app as app_module

URL = "https://github.com/o/r/commit/abc1234"
GUIDE = {"repo_url": "https://github.com/o/r", "concept": "commits"}


@pytest.fixture
def tavily(monkeypatch):
    fake = MagicMock()
    fake.search.return_value = {"results": [{"title": "t", "url": "https://github.com/x/y", "content": "c"}]}
    monkeypatch.setattr(app_module, "tavily_client", fake)
    return fake


@pytest.fixture
def analyze(client, commit, prompts, tavily):
    """Request an analysis, from a new address each time so the visitor limit stays out of the way."""
    addresses = iter(range(200))

    def send(url=URL, path="/api/commit", **extra):
        return client.post(path, json={"url": url, **extra},
                           environ_base={"REMOTE_ADDR": f"10.0.0.{next(addresses)}"})
    return send


@pytest.fixture
def ran(monkeypatch):
    """Replace the sandbox and count the runs."""
    fake = MagicMock(return_value={"available": True, "results": []})
    monkeypatch.setattr(app_module, "execute_code_proof", fake)
    return fake


# ── A successful request ──

def test_a_successful_analysis_has_every_part(analyze):
    response = analyze()
    data = response.get_json()
    assert response.status_code == 200 and data["success"] is True
    assert data["commit"]["message"] == "Fix it"
    assert data["explanation"]["problem"] == "a"
    assert data["web_evidence"][0]["source_type"] == "github"
    assert data["similar_patterns"][0]["repo"] == "x/y"
    assert "execution" not in data


def test_an_analysis_uses_two_searches(analyze, tavily):
    analyze()
    assert tavily.search.call_count == 2
    assert all(call.kwargs["search_depth"] == "basic" for call in tavily.search.call_args_list)
    assert all(call.kwargs["timeout"] > 0 for call in tavily.search.call_args_list)


# ── Remembering results ──

@pytest.mark.parametrize("again", [
    URL, URL + "/", URL + "?diff=split", "github.com/o/r/commit/abc1234",
    "http://www.github.com/O/R/commit/ABC1234",
])
def test_the_same_commit_is_only_analyzed_once(analyze, prompts, tavily, commit, again):
    first = analyze().get_json()
    assert first["success"] is True
    assert analyze(again).get_json() == first
    assert len(prompts) == 1
    assert tavily.search.call_count == 2
    assert commit.get_commit.call_count == 1


def test_different_commits_are_analyzed_separately(analyze, prompts):
    analyze()
    analyze("https://github.com/o/r/commit/def5678")
    analyze("https://github.com/o/other/commit/abc1234")
    assert len(prompts) == 3


def test_failures_are_not_remembered(analyze, prompts, tavily, monkeypatch):
    tavily.search.side_effect = RuntimeError("down")
    assert analyze().get_json()["web_evidence"] is None
    tavily.search.side_effect = None
    assert analyze().get_json()["web_evidence"]

    working = app_module.ask_groq
    other = "https://github.com/o/r/commit/def5678"
    monkeypatch.setattr(app_module, "ask_groq", lambda prompt, temperature: "unreadable")
    assert analyze(other).status_code == 502
    monkeypatch.setattr(app_module, "ask_groq", working)
    assert analyze(other).status_code == 200


def test_results_are_remembered_when_web_search_is_not_set_up(analyze, prompts, monkeypatch):
    monkeypatch.setattr(app_module, "tavily_client", None)
    analyze()
    analyze()
    assert len(prompts) == 1


def test_running_code_is_remembered_and_reuses_the_analysis(analyze, prompts, ran):
    analyze()
    assert "execution" in analyze(include_execution=True).get_json()
    assert "execution" in analyze(include_execution=True).get_json()
    assert "execution" in analyze(path="/api/execute").get_json()
    assert "execution" not in analyze().get_json()
    assert len(prompts) == 1
    assert ran.call_count == 1


def test_a_failed_run_is_not_remembered(analyze, ran):
    ran.return_value = {"available": False, "error": "x"}
    analyze(include_execution=True)
    analyze(include_execution=True)
    assert ran.call_count == 2


def test_guides_are_remembered(client, commit, monkeypatch):
    asked = MagicMock(return_value="WHAT IT IS: a snapshot")
    monkeypatch.setattr(app_module, "ask_groq", asked)
    app_module.g.get_repo.return_value.get_commits.return_value = []
    first = client.post("/api/git-guide", json=GUIDE).get_json()
    assert first["success"] is True and first["explanation_sections"]["what_it_is"] == "a snapshot"
    assert client.post("/api/git-guide", json=GUIDE).get_json() == first
    client.post("/api/git-guide", json={**GUIDE, "concept": "merging"})
    assert asked.call_count == 2


def test_memory_forgets_old_results_and_stays_small(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(app_module.time, "monotonic", lambda: now[0])
    recent = app_module.RecentResults(size=2, seconds=60)
    recent.put("a", 1)
    recent.put("b", 2)
    assert recent.get("a") == 1
    recent.put("c", 3)
    assert recent.get("b") is None, "the least recently used result goes first"
    assert (recent.get("a"), recent.get("c")) == (1, 3)
    now[0] += 61
    assert recent.get("a") is None


# ── Daily allowances ──

def commit_url(n):
    return f"https://github.com/o/r/commit/{n:07x}"


def test_the_daily_allowance_is_shared_but_recent_commits_still_work(analyze, prompts, monkeypatch):
    monkeypatch.setitem(app_module.DAILY_LIMITS, "analysis", 2)
    assert [analyze(commit_url(n)).status_code for n in range(3)] == [200, 200, 429]
    assert len(prompts) == 2
    assert "daily limit" in analyze(commit_url(9)).get_json()["error"]
    assert analyze(commit_url(0)).status_code == 200


def test_requests_that_cost_nothing_do_not_use_the_allowance(analyze, commit, monkeypatch):
    monkeypatch.setitem(app_module.DAILY_LIMITS, "analysis", 1)
    for _ in range(5):
        assert analyze("https://github.com/o/r").status_code == 400
    app_module.g.get_repo.return_value.private = True
    assert analyze().status_code == 404
    app_module.g.get_repo.return_value.private = False
    assert [analyze().status_code for _ in range(3)] == [200, 200, 200]


def test_guides_have_their_own_allowance(client, commit, prompts, monkeypatch):
    monkeypatch.setitem(app_module.DAILY_LIMITS, "analysis", 0)
    monkeypatch.setitem(app_module.DAILY_LIMITS, "guide", 1)
    app_module.g.get_repo.return_value.get_commits.return_value = []
    assert client.post("/api/git-guide", json=GUIDE).status_code == 200
    assert client.post("/api/git-guide", json={**GUIDE, "concept": "merging"}).status_code == 429


def test_when_no_runs_are_left_the_analysis_is_still_returned(analyze, commit, monkeypatch):
    monkeypatch.setattr(app_module, "e2b_key", "test-key")
    monkeypatch.setitem(app_module.DAILY_LIMITS, "run", 0)
    data = analyze(include_execution=True).get_json()
    assert data["success"] is True and data["explanation"]["problem"] == "a"
    assert data["execution"]["available"] is False
    assert "daily limit" in data["execution"]["error"]


def test_default_limits_fit_the_free_plans():
    limits = app_module.DAILY_LIMITS
    groq_requests_per_day, tavily_credits_per_month = 100, 1000
    attempts, searches = 1 + app_module.AI_RETRIES, 2
    assert (limits["analysis"] + limits["guide"]) * attempts <= groq_requests_per_day
    assert limits["analysis"] * searches * 31 <= tavily_credits_per_month


def test_a_busy_ai_service_is_explained(analyze, monkeypatch):
    error = app_module.RateLimitError("secret", response=MagicMock(status_code=429), body=None)
    monkeypatch.setattr(app_module, "ask_groq", MagicMock(side_effect=error))
    response = analyze()
    assert response.status_code == 503
    assert "few minutes" in response.get_json()["error"]
