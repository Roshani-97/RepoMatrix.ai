"""A saved result must not outlive public access to its repository."""
from unittest.mock import MagicMock

import pytest
import requests
from github import RateLimitExceededException, UnknownObjectException

import app as app_module

GITHUB = "https://github.com/o/r/commit/abc1234"
GITLAB = "https://gitlab.com/o/r/-/commit/abc1234"
GUIDE = {"repo_url": "https://github.com/o/r", "concept": "commits"}
SECRET = "Fix it"  # the commit message, which must not appear once the repository is private


@pytest.fixture(autouse=True)
def services(commit, prompts, monkeypatch):
    monkeypatch.setattr(app_module, "tavily_client", None)
    monkeypatch.setattr(app_module, "execute_code_proof",
                        MagicMock(return_value={"available": True, "results": [{"output": SECRET}]}))
    app_module.g.get_repo.return_value.get_commits.return_value = [commit]


@pytest.fixture
def gitlab(monkeypatch):
    """GitLab's API. Set gitlab.status to change what it answers."""
    class FakeGitLab:
        status = 200
        calls = []

        def get(self, url, **kwargs):
            self.calls.append(url)
            assert kwargs["timeout"] > 0 and "headers" not in kwargs
            answer = [] if url.endswith("/diff") else {"message": SECRET, "author_name": "Ada"}
            response = MagicMock(status_code=self.status)
            response.json.return_value = answer
            if self.status >= 500:
                response.raise_for_status.side_effect = requests.HTTPError("down")
            return response

    fake = FakeGitLab()
    fake.calls = []
    monkeypatch.setattr(app_module.requests, "get", fake.get)
    return fake


def make_private():
    app_module.g.get_repo.return_value.private = True


def make_invisible():
    """What GitHub answers when our token cannot see the repository, or it was deleted."""
    app_module.g.get_repo.side_effect = UnknownObjectException(404, {})


REQUESTS = [
    ("/api/commit", {"url": GITHUB}),
    ("/api/commit", {"url": GITHUB, "include_execution": True}),
    ("/api/execute", {"url": GITHUB}),
    ("/api/git-guide", GUIDE),
]


@pytest.mark.parametrize("hide", [make_private, make_invisible])
@pytest.mark.parametrize("path, body", REQUESTS)
def test_github_results_stop_when_the_repo_is_no_longer_public(client, path, body, hide):
    assert SECRET in client.post(path, json=body).get_data(as_text=True)
    hide()
    response = client.post(path, json=body)
    assert response.status_code == 404
    assert SECRET not in response.get_data(as_text=True)


def test_a_saved_analysis_cannot_be_reached_through_the_execute_route(client):
    client.post("/api/commit", json={"url": GITHUB, "include_execution": True})
    make_private()
    assert client.post("/api/execute", json={"url": GITHUB}).status_code == 404


@pytest.mark.parametrize("status", [401, 403, 404])
@pytest.mark.parametrize("path, extra", [("/api/commit", {}), ("/api/commit", {"include_execution": True}),
                                         ("/api/execute", {})])
def test_gitlab_results_stop_when_the_project_is_no_longer_public(client, gitlab, path, extra, status):
    body = {"url": GITLAB, **extra}
    assert SECRET in client.post(path, json=body).get_data(as_text=True)
    gitlab.status = status
    response = client.post(path, json=body)
    assert response.status_code == 404
    assert SECRET not in response.get_data(as_text=True)


def test_if_visibility_cannot_be_checked_nothing_is_shown(client, gitlab):
    for url in (GITHUB, GITLAB):
        assert client.post("/api/commit", json={"url": url}).status_code == 200
    app_module.g.get_repo.side_effect = RateLimitExceededException(403, {})
    gitlab.status = 500
    for url in (GITHUB, GITLAB):
        response = client.post("/api/commit", json={"url": url})
        assert response.status_code in (502, 503)
        assert SECRET not in response.get_data(as_text=True)


def test_the_check_is_cheap_while_the_repository_stays_public(client, gitlab, commit, prompts):
    for url in (GITHUB, GITLAB):
        client.post("/api/commit", json={"url": url})
    app_module.g.get_repo.reset_mock()
    gitlab.calls.clear()
    for url in (GITHUB, GITLAB):
        assert client.post("/api/commit", json={"url": url}).status_code == 200
    assert app_module.g.get_repo.call_count == 1
    assert commit.get_commit.call_count == 0, "the commit itself is not downloaded again"
    assert len(gitlab.calls) == 1 and not gitlab.calls[0].endswith("/diff")
    assert len(prompts) == 2, "one per commit, none for the repeats"
