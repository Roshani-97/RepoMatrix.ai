"""A saved result is only shown if the same commit is still public in the same repository."""
from unittest.mock import MagicMock

import pytest
import requests
from github import GithubException, RateLimitExceededException, UnknownObjectException

import app as app_module

GITHUB = "https://github.com/o/r/commit/abc1234"
GITLAB = "https://gitlab.com/o/r/-/commit/abc1234"
GUIDE = ("/api/git-guide", {"repo_url": "https://github.com/o/r", "concept": "commits"})
OLD = "Fix the old secret"  # saved text that must disappear with its commit
NEW = "Fix something new"


def commit_routes(url):
    return [
        ("/api/commit", {"url": url}),
        ("/api/commit", {"url": url, "include_execution": True}),
        ("/api/execute", {"url": url}),
    ]


@pytest.fixture(autouse=True)
def run_code(monkeypatch):
    """The sandbox returns the commit message, so a stale run can be recognized."""
    monkeypatch.setattr(app_module, "tavily_client", None)
    fake = MagicMock(side_effect=lambda c: {"available": True, "results": [{"output": c["message"]}]})
    monkeypatch.setattr(app_module, "execute_code_proof", fake)
    return fake


@pytest.fixture
def github(commit, prompts):
    """GitHub's answers. The tests change them to simulate what happens to a repository."""
    repo = app_module.g.get_repo.return_value
    commit.commit.message = OLD
    repo.get_commits.return_value = [commit]

    class FakeGitHub:
        asked = prompts

        def private(self):
            repo.private = True

        def deleted(self):
            app_module.g.get_repo.side_effect = UnknownObjectException(404, {})

        def commit_gone(self, status=404):
            """The repository is still public, but this commit cannot be read."""
            error = GithubException(status, {})
            repo.get_git_commit.side_effect = error
            repo.get_commit.side_effect = error
            replacement = MagicMock(sha="fff9999eee")
            replacement.commit.message = NEW
            replacement.commit.author.name = "Ada"
            replacement.commit.author.date = commit.commit.author.date
            repo.get_commits.return_value = [replacement]

        def recreated(self):
            """A new repository took the name, without the old commit."""
            repo.id = 2
            self.commit_gone()

        def recreated_with_same_commit(self):
            repo.id = 2
            commit.commit.message = NEW

        def failing(self, error):
            app_module.g.get_repo.side_effect = error

    fake = FakeGitHub()
    fake.repo = repo
    return fake


@pytest.fixture
def gitlab(prompts, monkeypatch):
    """GitLab's API, which only ever sees requests without a token."""
    class FakeGitLab:
        status = 200
        project_id = 1
        message = OLD
        asked = prompts

        def get(self, url, **kwargs):
            self.calls.append(url)
            assert kwargs["timeout"] > 0 and "headers" not in kwargs
            answer = [] if url.endswith("/diff") else {
                "id": "abc1234def", "project_id": self.project_id, "message": self.message, "author_name": "Ada"}
            response = MagicMock(status_code=self.status)
            response.json.return_value = answer
            if self.status >= 500:
                response.raise_for_status.side_effect = requests.HTTPError("down")
            return response

    fake = FakeGitLab()
    fake.calls = []
    monkeypatch.setattr(app_module.requests, "get", fake.get)
    return fake


def show(client, route):
    app_module.limiter.reset()
    path, body = route
    response = client.post(path, json=body)
    return response.status_code, response.get_data(as_text=True)


def save(client, *routes):
    for route in routes:
        status, text = show(client, route)
        assert status == 200 and OLD in text


# ── Normal public repository and commit ──

@pytest.mark.parametrize("route", commit_routes(GITHUB) + [GUIDE])
def test_github_results_are_reused_while_the_commit_is_public(client, github, run_code, route):
    save(client, route)
    asked, runs = len(github.asked), run_code.call_count
    save(client, route, route)
    assert (len(github.asked), run_code.call_count) == (asked, runs), "no AI or sandbox work was repeated"


def test_the_github_check_is_small_and_uses_the_exact_commit(client, github, commit):
    save(client, commit_routes(GITHUB)[0])
    app_module.g.get_repo.reset_mock()
    save(client, commit_routes(GITHUB)[0])
    assert app_module.g.get_repo.call_count == 1
    github.repo.get_git_commit.assert_called_once_with("abc1234def")
    github.repo.get_commit.assert_not_called()


@pytest.mark.parametrize("route", commit_routes(GITLAB))
def test_gitlab_results_are_reused_while_the_commit_is_public(client, gitlab, run_code, route):
    save(client, route)
    asked, runs = len(gitlab.asked), run_code.call_count
    save(client, route, route)
    assert (len(gitlab.asked), run_code.call_count) == (asked, runs)


def test_the_gitlab_check_is_one_request_for_the_exact_commit(client, gitlab):
    save(client, commit_routes(GITLAB)[0])
    gitlab.calls.clear()
    save(client, commit_routes(GITLAB)[0])
    assert [url.rsplit("/", 1)[1] for url in gitlab.calls] == ["abc1234def"]


# ── Repository made private or deleted ──

@pytest.mark.parametrize("change", ["private", "deleted"])
@pytest.mark.parametrize("route", commit_routes(GITHUB) + [GUIDE])
def test_nothing_is_shown_once_a_github_repo_is_not_public(client, github, route, change):
    save(client, route)
    getattr(github, change)()
    status, text = show(client, route)
    assert status == 404 and OLD not in text


# ── Repository deleted, then the name used again ──

@pytest.mark.parametrize("route", commit_routes(GITHUB))
def test_a_recreated_github_repo_does_not_show_the_old_commit(client, github, route):
    save(client, *commit_routes(GITHUB))
    github.recreated()
    status, text = show(client, route)
    assert status == 404 and OLD not in text


@pytest.mark.parametrize("route", commit_routes(GITHUB) + [GUIDE])
def test_a_recreated_github_repo_gets_its_own_results(client, github, route):
    save(client, *commit_routes(GITHUB), GUIDE)
    github.recreated_with_same_commit()
    status, text = show(client, route)
    assert status == 200 and NEW in text and OLD not in text


@pytest.mark.parametrize("route", commit_routes(GITLAB))
def test_a_recreated_gitlab_project_gets_its_own_results(client, gitlab, route):
    save(client, *commit_routes(GITLAB))
    gitlab.project_id, gitlab.message = 2, NEW
    status, text = show(client, route)
    assert status == 200 and NEW in text and OLD not in text


# ── Public repository, but the commit was removed or cannot be read ──

@pytest.mark.parametrize("answer", [404, 409, 422, 451])
@pytest.mark.parametrize("route", commit_routes(GITHUB))
def test_a_github_commit_that_cannot_be_read_is_not_shown(client, github, route, answer):
    save(client, *commit_routes(GITHUB))
    github.commit_gone(answer)
    status, text = show(client, route)
    assert status in (404, 502) and OLD not in text


@pytest.mark.parametrize("answer", [401, 403, 404])
@pytest.mark.parametrize("route", commit_routes(GITLAB))
def test_a_gitlab_commit_that_cannot_be_read_is_not_shown(client, gitlab, route, answer):
    save(client, *commit_routes(GITLAB))
    gitlab.status = answer
    status, text = show(client, route)
    assert status == 404 and OLD not in text


def test_a_guide_drops_commits_that_were_rewritten(client, github):
    save(client, GUIDE)
    github.commit_gone()
    status, text = show(client, GUIDE)
    assert status == 200 and NEW in text and OLD not in text
    assert len(github.asked) == 2, "the old AI text mentioned the old commit, so it is not reused"


@pytest.mark.parametrize("has_examples", [True, False])
def test_a_recreated_repo_does_not_reuse_the_old_guide_text(client, github, has_examples):
    if not has_examples:
        github.repo.get_commits.return_value = []
    assert show(client, GUIDE)[0] == 200
    github.repo.id = 2
    assert show(client, GUIDE)[0] == 200
    assert len(github.asked) == 2


# ── The check itself fails ──

@pytest.mark.parametrize("error", [RateLimitExceededException(403, {}), GithubException(500, {}),
                                   requests.Timeout("slow")])
@pytest.mark.parametrize("step", ["get_repo", "get_git_commit"])
@pytest.mark.parametrize("route", commit_routes(GITHUB))
def test_nothing_is_shown_if_github_cannot_be_asked(client, github, route, step, error):
    save(client, *commit_routes(GITHUB))
    if step == "get_repo":
        github.failing(error)
    else:
        github.repo.get_git_commit.side_effect = error
    status, text = show(client, route)
    assert status in (502, 503) and OLD not in text


def test_no_guide_is_shown_if_github_cannot_be_asked(client, github):
    save(client, GUIDE)
    github.repo.get_commits.side_effect = RateLimitExceededException(403, {})
    status, text = show(client, GUIDE)
    assert status == 503 and OLD not in text


@pytest.mark.parametrize("route", commit_routes(GITLAB))
def test_nothing_is_shown_if_gitlab_cannot_be_asked(client, gitlab, route):
    save(client, *commit_routes(GITLAB))
    gitlab.status = 500
    status, text = show(client, route)
    assert status == 502 and OLD not in text
