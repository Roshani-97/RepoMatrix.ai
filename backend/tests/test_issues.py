import pytest

import app as app_module

ISSUE = {
    "title": "Fix the docs",
    "url": "https://api.github.com/repos/o/r/issues/1",
    "html_url": "https://github.com/o/r/issues/1",
    "repository_url": "https://api.github.com/repos/o/r",
    "labels": [{"name": "good first issue"}],
    "body": "Details",
    "created_at": "2026-01-02T00:00:00Z",
}


@pytest.fixture
def github_api(monkeypatch):
    """Replace GitHub's HTTP layer, so the real PyGithub query building is tested."""
    class FakeApi:
        items = []
        queries = []

        def __call__(self, verb, url, parameters=None, *args, **kwargs):
            if "/search/issues" in url:
                self.queries.append(parameters["q"])
                return {}, {"total_count": len(self.items), "items": self.items}
            return {}, {"full_name": "o/r", "url": url}

    fake = FakeApi()
    fake.queries = []
    monkeypatch.setattr(app_module.g.requester, "requestJsonAndCheck", fake)
    return fake


def test_query_contains_only_the_intended_filters(client, github_api):
    client.get("/api/issues?q=cli&lang=python")
    assert github_api.queries[0] == 'cli language:python label:"good first issue" is:issue is:open'


def test_no_matches_is_an_empty_success(client, github_api):
    data = client.get("/api/issues?q=nothing").get_json()
    assert data["success"] is True
    assert data["issues"] == []


def test_returns_at_most_ten_issues(client, github_api):
    github_api.items = [ISSUE] * 12
    data = client.get("/api/issues?q=docs").get_json()
    assert data["count"] == 10
    assert data["issues"][0]["repo"] == "o/r"
    assert data["issues"][0]["title"] == "Fix the docs"
