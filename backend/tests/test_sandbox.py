import base64
from unittest.mock import MagicMock

import e2b_code_interpreter
import pytest

import app as app_module


def commit_with(*files):
    return {"files_changed": [{"filename": name, "patch": patch} for name, patch in files]}


def finished(code=0, out="", err=""):
    """What the sandbox prints after running one file."""
    encode = lambda text: base64.b64encode(text.encode()).decode()
    return MagicMock(stdout=f"{code}\n{encode(out)}\n{encode(err)}\n")


@pytest.fixture
def sandbox(monkeypatch):
    fake = MagicMock()
    running = fake.create.return_value.__enter__.return_value
    fake.create.return_value.__exit__.return_value = False
    running.commands.run.return_value = finished(out="hi\n")
    monkeypatch.setattr(e2b_code_interpreter, "Sandbox", fake)
    monkeypatch.setattr(app_module, "e2b_key", "test-key")
    fake.run = running.commands.run
    fake.write = running.files.write
    return fake


def run(*files):
    return app_module.execute_code_proof(commit_with(*files))


# ── Which code runs ──

def test_every_plus_is_stripped_and_indentation_is_kept():
    patch = "@@ -1,2 +1,3 @@\n context\n-old = 1\n+def f():\n+    return 1\n+\n+++i"
    [snippet] = app_module.extract_added_python(commit_with(("a.py", patch)))
    assert snippet["file"] == "a.py"
    assert snippet["code"] == "def f():\n    return 1\n\n++i"


def test_indented_additions_are_moved_to_the_left_margin():
    code = app_module.extract_added_python(commit_with(("a.py", "@@\n+    x = 1\n+    print(x)")))
    assert code[0]["code"] == "x = 1\nprint(x)"


def test_only_python_files_run(sandbox):
    result = run(("run.sh", "+rm -rf /"), ("a.js", "+x"), ("notes.py.txt", "+x"), ("ok.PY", "+print('hi')"))
    assert [r["file"] for r in result["results"]] == ["ok.PY"]
    sandbox.run.assert_called_once()
    assert sandbox.write.call_args.args[1] == "print('hi')"


def test_no_python_means_no_sandbox_is_started(sandbox):
    assert run(("a.js", "+x"))["available"] is False
    sandbox.create.assert_not_called()


def test_a_hostile_filename_never_reaches_the_shell(sandbox):
    run(("$(touch hacked);`id`.py", "+x = 1"))
    assert "hacked" not in sandbox.run.call_args.args[0]
    assert "hacked" not in sandbox.write.call_args.args[0]


# ── What is reported ──

def test_printed_output_is_shown(sandbox):
    [result] = run(("a.py", "+print('hi')"))["results"]
    assert result["success"] is True and result["output"] == "hi"


def test_no_output_is_explained(sandbox):
    sandbox.run.return_value = finished()
    [result] = run(("a.py", "+x = 1"))["results"]
    assert result["success"] is True and "no output" in result["output"]


def test_code_that_crashes_is_reported_as_failed(sandbox):
    sandbox.run.return_value = finished(1, "partial", "Traceback:\n  line 1\nNameError: name 'x' is not defined\n")
    [result] = run(("a.py", "+x"))["results"]
    assert result["success"] is False
    assert result["output"] == "NameError: name 'x' is not defined"


def test_a_failure_without_a_message_shows_the_exit_code(sandbox):
    sandbox.run.return_value = finished(3)
    [result] = run(("a.py", "+x"))["results"]
    assert result["success"] is False and "code 3" in result["output"]


@pytest.mark.parametrize("code", [124, 137])
def test_slow_code_is_reported_as_stopped(sandbox, code):
    sandbox.run.return_value = finished(code)
    [result] = run(("a.py", "+while True: pass"))["results"]
    assert result["success"] is False and "10 seconds" in result["output"]


def test_output_that_is_not_valid_text_is_still_shown(sandbox):
    sandbox.run.return_value = MagicMock(stdout=f"0\n{base64.b64encode(bytes([255, 104, 105])).decode()}\n\n")
    [result] = run(("a.py", "+x"))["results"]
    assert result["success"] is True and "hi" in result["output"]


# ── Files do not affect each other ──

def test_one_broken_file_does_not_lose_the_other_result(sandbox, caplog):
    sandbox.run.side_effect = [finished(out="fine"), RuntimeError("secret-detail")]
    result = run(("a.py", "+1"), ("b.py", "+2"))
    first, second = result["results"]
    assert result["available"] is True
    assert first["output"] == "fine"
    assert second["success"] is False and "secret-detail" not in second["output"]
    assert "secret-detail" in caplog.text


def test_each_file_runs_in_its_own_folder(sandbox):
    run(("a.py", "+1"), ("b.py", "+2"))
    folders = [call.args[0].rsplit("/", 1)[0] for call in sandbox.write.call_args_list]
    assert len(set(folders)) == 2
    for folder, call in zip(folders, sandbox.run.call_args_list):
        assert folder in call.args[0]


def test_a_sandbox_fault_is_not_remembered(client, commit, sandbox):
    body = {"url": "https://github.com/o/r/commit/abc1234"}
    sandbox.run.side_effect = [RuntimeError("fault"), finished(out="fine")]
    assert client.post("/api/execute", json=body).get_json()["execution"]["results"][0]["success"] is False
    assert client.post("/api/execute", json=body).get_json()["execution"]["results"][0]["output"] == "fine"


# ── Containment ──

def test_sandbox_has_no_internet_and_a_short_life(sandbox):
    run(("a.py", "+x = 1"))
    options = sandbox.create.call_args.kwargs
    assert options["allow_internet_access"] is False
    assert options["timeout"] <= 60


def test_output_is_cut_inside_the_sandbox(sandbox):
    run(("a.py", "+x = 1"))
    command = sandbox.run.call_args.args[0]
    assert "head -c 2000" in command and "tail -c 2000" in command
    assert "> out.txt 2> err.txt" in command


def test_sandbox_errors_are_logged_not_shown(sandbox, caplog):
    sandbox.create.side_effect = RuntimeError("secret-detail")
    result = run(("a.py", "+x"))
    assert result["available"] is False
    assert "secret-detail" not in result["error"]
    assert "secret-detail" in caplog.text
