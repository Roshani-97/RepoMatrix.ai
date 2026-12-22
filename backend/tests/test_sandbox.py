from unittest.mock import MagicMock

import e2b_code_interpreter
import pytest
from e2b_code_interpreter.models import Execution, ExecutionError, Logs

import app as app_module


def commit_with(*files):
    return {"files_changed": [{"filename": name, "patch": patch} for name, patch in files]}


@pytest.fixture
def sandbox(monkeypatch):
    fake = MagicMock()
    running = fake.create.return_value.__enter__.return_value
    running.run_code.return_value = Execution(logs=Logs(stdout=["hi\n"]))
    monkeypatch.setattr(e2b_code_interpreter, "Sandbox", fake)
    monkeypatch.setattr(app_module, "e2b_key", "test-key")
    fake.run_code = running.run_code
    return fake


def test_every_plus_is_stripped_and_indentation_is_kept():
    patch = "@@ -1,2 +1,3 @@\n context\n-old = 1\n+def f():\n+    return 1\n+\n+++i"
    [snippet] = app_module.extract_added_python(commit_with(("a.py", patch)))
    assert snippet["file"] == "a.py"
    assert snippet["code"] == "def f():\n    return 1\n\n++i"


def test_indented_additions_are_moved_to_the_left_margin():
    code = app_module.extract_added_python(commit_with(("a.py", "@@\n+    x = 1\n+    print(x)")))
    assert code[0]["code"] == "x = 1\nprint(x)"


def test_only_python_files_run(client, sandbox):
    result = app_module.execute_code_proof(commit_with(
        ("run.sh", "+rm -rf /"), ("a.js", "+x"), ("notes.py.txt", "+x"), ("ok.PY", "+print('hi')")))
    assert [r["file"] for r in result["results"]] == ["ok.PY"]
    sandbox.run_code.assert_called_once()


def test_no_python_means_no_sandbox_is_started(sandbox):
    result = app_module.execute_code_proof(commit_with(("a.js", "+x")))
    assert result["available"] is False
    sandbox.create.assert_not_called()


def test_printed_output_is_shown(sandbox):
    result = app_module.execute_code_proof(commit_with(("a.py", "+print('hi')")))["results"][0]
    assert result["success"] is True
    assert result["output"] == "hi"


def test_code_that_crashes_is_reported_as_failed(sandbox):
    sandbox.run_code.return_value = Execution(error=ExecutionError("NameError", "name 'x' is not defined", ""))
    result = app_module.execute_code_proof(commit_with(("a.py", "+x")))["results"][0]
    assert result["success"] is False
    assert "NameError: name 'x' is not defined" in result["output"]


def test_sandbox_has_no_internet_and_a_short_life(sandbox):
    app_module.execute_code_proof(commit_with(("a.py", "+x = 1")))
    options = sandbox.create.call_args.kwargs
    assert options["allow_internet_access"] is False
    assert options["timeout"] <= 60


def test_sandbox_errors_are_logged_not_shown(sandbox, caplog):
    sandbox.create.side_effect = RuntimeError("secret-detail")
    result = app_module.execute_code_proof(commit_with(("a.py", "+x")))
    assert result["available"] is False
    assert "secret-detail" not in result["error"]
    assert "secret-detail" in caplog.text
