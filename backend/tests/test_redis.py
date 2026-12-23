"""Limits are counted in Redis, so that every server shares them and nothing works without it."""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import MagicMock

import fakeredis
import pytest
from redis.exceptions import AuthenticationError, ConnectionError, ResponseError, TimeoutError

import app as app_module

BACKEND = Path(__file__).resolve().parents[1]
LIMITED = [("POST", "/api/commit"), ("POST", "/api/execute"), ("POST", "/api/git-guide"), ("GET", "/api/issues?q=x")]
NOT_A_COMMIT = {"url": "https://github.com/o/r"}


@pytest.fixture(scope="module")
def redis_url():
    server = fakeredis.TcpFakeServer(("127.0.0.1", 0), server_type="redis")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"redis://127.0.0.1:{server.server_address[1]}/0"
    server.shutdown()


def run_instances(redis_url, task, instances, count):
    """Start several separate servers, let them work at the same moment, and collect the results."""
    env = {**os.environ, "REDIS_URL": redis_url, "PYTHONPATH": str(BACKEND)}
    started = [subprocess.Popen([sys.executable, str(BACKEND / "tests" / "instance.py"), task, str(count)],
                                env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
               for _ in range(instances)]
    outputs = [None] * instances

    def finish(n):
        outputs[n] = started[n].communicate("go\n", timeout=50)[0]

    threads = [threading.Thread(target=finish, args=(n,)) for n in range(instances)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    return [result for output in outputs for result in json.loads(output.splitlines()[-1])]


# ── Shared, exact counting ──

def test_one_visitor_has_one_limit_across_servers(redis_url):
    results = run_instances(redis_url, "visit", instances=3, count=6)
    assert sorted(results) == [400] * 5 + [429] * 13


def test_the_daily_total_is_exact_when_servers_compete(redis_url):
    results = run_instances(redis_url, "allowance", instances=3, count=10)
    assert results.count(True) == app_module.DAILY_LIMITS["analysis"] == 15
    # A server that starts later, for example after a deployment, sees the same total.
    assert not any(run_instances(redis_url, "allowance", instances=1, count=3))


# ── Redis is unavailable ──

@pytest.fixture
def broken_redis(monkeypatch):
    def fail_with(error):
        monkeypatch.setattr(app_module.limiter.storage, "incr", MagicMock(side_effect=error))
    return fail_with


@pytest.mark.parametrize("error", [
    ConnectionError("secret-host refused"), TimeoutError("secret-host slow"), AuthenticationError("secret-password"),
    ResponseError("ERR max requests limit exceeded"),
])
@pytest.mark.parametrize("method, path", LIMITED)
def test_nothing_runs_if_redis_fails(client, broken_redis, caplog, monkeypatch, method, path, error):
    work = MagicMock()
    for name in ("load_commit", "ask_groq", "search_web", "execute_code_proof", "g"):
        monkeypatch.setattr(app_module, name, work)
    broken_redis(error)
    for _ in range(3):
        response = client.open(path, method=method, json=NOT_A_COMMIT if method == "POST" else None)
        assert response.status_code == 503
        assert "secret" not in response.get_data(as_text=True)
    assert work.mock_calls == []
    assert str(error) in caplog.text


def test_redis_failing_halfway_still_stops_paid_work(client, commit, prompts, monkeypatch):
    monkeypatch.setattr(app_module, "use_daily_allowance", MagicMock(side_effect=ConnectionError("down")))
    response = client.post("/api/commit", json={"url": "https://github.com/o/r/commit/abc1234"})
    assert response.status_code == 503
    assert prompts == []


def test_the_page_and_health_check_work_without_redis(client, broken_redis):
    broken_redis(ConnectionError("down"))
    assert client.get("/").status_code == client.get("/api/health").status_code == 200


def test_memory_is_never_a_fallback():
    assert app_module.limiter._in_memory_fallback_enabled is False
    assert app_module.limiter._swallow_errors is False


# ── Configuration ──

@pytest.mark.parametrize("method, path", LIMITED)
def test_the_api_is_off_if_limits_are_not_set_up(client, monkeypatch, method, path):
    monkeypatch.setattr(app_module, "limits_ready", False)
    response = client.open(path, method=method, json=NOT_A_COMMIT if method == "POST" else None)
    assert response.status_code == 503
    assert client.get("/api/health").status_code == 200


@pytest.mark.parametrize("url, local, expected", [
    ("rediss://default:pw@x.upstash.io:6379", False, ("rediss://default:pw@x.upstash.io:6379", True)),
    ("redis://127.0.0.1:6379", False, ("redis://127.0.0.1:6379", True)),
    ("redis://default:pw@x.upstash.io:6379", False, ("memory://", False)),  # would send the password unencrypted
    ("https://x.upstash.io", False, ("memory://", False)),
    ("memory://", False, ("memory://", False)),
    ("", False, ("memory://", False)),
    (None, False, ("memory://", False)),
    ("", True, ("memory://", True)),
])
def test_where_limits_are_counted(url, local, expected):
    assert app_module.choose_limit_storage(url, local) == expected
