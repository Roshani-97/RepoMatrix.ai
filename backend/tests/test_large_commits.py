"""A huge commit must not tie up the server or overflow the AI prompt."""
from unittest.mock import MagicMock

import app as app_module
from conftest import github_file

URL = "https://github.com/o/r/commit/abc1234"


def test_only_the_first_files_are_downloaded(commit):
    downloaded = []

    def files():
        for n in range(3000):
            downloaded.append(n)
            yield github_file(f"{n}.py")

    commit.files = files()
    result = app_module.load_commit(URL)
    assert len(result["files_changed"]) == app_module.MAX_FILES
    assert len(downloaded) == app_module.MAX_FILES + 1
    assert commit.get_commit.call_args.kwargs["commit_files_per_page"] == app_module.MAX_FILES + 1
    assert result["shortened"] is True


def test_long_patches_and_messages_are_shortened(commit):
    commit.files = [github_file(patch="+" + "x" * 300_000), github_file("b.py")]
    commit.commit.message = "M" * 200_000
    result = app_module.load_commit(URL)
    big, small = result["files_changed"]
    assert len(big["patch"]) == app_module.MAX_PATCH_CHARS and big["patch_shortened"] is True
    assert small["patch_shortened"] is False
    assert len(result["message"]) == app_module.MAX_MESSAGE_CHARS
    assert result["shortened"] is True


def test_a_normal_commit_is_unchanged(commit, prompts):
    result = app_module.load_commit(URL)
    assert result["shortened"] is False
    assert result["message"] == "Fix it"
    assert result["files_changed"][0]["patch"] == "@@ -1 +1 @@\n+x = 1"
    assert app_module.explain_with_groq(result, [])["partial"] is False
    assert "+x = 1" in prompts[0]


def test_the_prompt_stays_small_whatever_the_commit_holds(commit, prompts):
    commit.files = [github_file("n" * 4000, "+" + "x" * 300_000 + "\n+y" * 500)] * 5
    commit.commit.message = "M" * 200_000
    commit.commit.author.name = "A" * 50_000
    evidence = [{"title": "t" * 80, "snippet": "s" * 150}] * 3
    result = app_module.explain_with_groq(app_module.load_commit(URL), evidence)
    assert len(prompts[0]) < 12_000
    assert result["partial"] is True
    assert "Only part of this commit is shown" in prompts[0]


def test_one_long_line_does_not_hide_the_lines_after_it(commit, prompts):
    commit.files = [github_file("a.js", "+" + "x" * 10_000 + "\n+important()")]
    app_module.explain_with_groq(app_module.load_commit(URL), [])
    assert "+important()" in prompts[0]


def test_gitlab_commits_are_limited_too(monkeypatch):
    response = MagicMock(status_code=200)
    diff = {"new_path": "a.py", "diff": "+" + "x" * 300_000}
    response.json.side_effect = [{"id": "abc1234", "project_id": 1, "message": "m"}, [dict(diff) for _ in range(100)]]
    monkeypatch.setattr(app_module.requests, "get", MagicMock(return_value=response))
    result = app_module.load_commit("https://gitlab.com/o/r/-/commit/abc1234")
    assert len(result["files_changed"]) == app_module.MAX_FILES
    assert len(result["files_changed"][0]["patch"]) == app_module.MAX_PATCH_CHARS


def test_half_a_file_is_never_run():
    files = [{"filename": "a.py", "patch": "+x = 1", "patch_shortened": True}]
    sandbox = MagicMock()
    [snippet] = app_module.extract_added_python({"files_changed": files})
    result = app_module.run_snippet(sandbox, snippet, "/home/user/file0")
    assert result["skipped"] is True and "too large" in result["output"]
    assert sandbox.mock_calls == []
