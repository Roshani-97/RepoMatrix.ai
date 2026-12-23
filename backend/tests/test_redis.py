"""Limits are counted in Redis, so that every server shares them and nothing works without it."""
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock

import fakeredis
import pytest
from limits.storage import storage_from_string
from redis.connection import SSLConnection
from redis.exceptions import AuthenticationError, ConnectionError, ResponseError, TimeoutError

import app as app_module

BACKEND = Path(__file__).resolve().parents[1]
LIMITED = [("POST", "/api/commit"), ("POST", "/api/execute"), ("POST", "/api/git-guide"), ("GET", "/api/issues?q=x")]
NOT_A_COMMIT = {"url": "https://github.com/o/r"}
REAL_CONNECT, REAL_GETADDRINFO = socket.socket.connect, socket.getaddrinfo


@pytest.fixture(scope="module")
def redis_url():
    server = fakeredis.TcpFakeServer(("127.0.0.1", 0), server_type="redis")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"redis://127.0.0.1:{server.server_address[1]}"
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


def test_one_visitor_gets_exactly_five_analyses_across_servers(redis_url):
    results = run_instances(redis_url + "/1", "one_visitor", instances=3, count=10)
    assert results.count(True) == app_module.ANALYSES_PER_VISITOR == 5


def test_many_visitors_still_share_exactly_fifteen_analyses(redis_url):
    results = run_instances(redis_url + "/2", "many_visitors", instances=3, count=10)
    assert results.count(True) == app_module.DAILY_LIMITS["analysis"] == 15


# ── Connections that die while nobody uses them ──

class Wire:
    """Sits between the app and Redis, so that a test can break the connection in different ways."""

    def __init__(self, port):
        self.port = port
        self.clients = []
        self.dead = set()  # connections that silently swallow everything
        self.lose_replies = False
        self.listener = socket.create_server(("127.0.0.1", 0))
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                client, _ = self.listener.accept()
            except OSError:
                return
            redis = socket.socket()
            REAL_CONNECT(redis, ("127.0.0.1", self.port))
            number = len(self.clients)
            self.clients.append(client)
            for source, target, is_reply in ((client, redis, False), (redis, client, True)):
                threading.Thread(target=self.pump, args=(number, source, target, is_reply), daemon=True).start()

    def pump(self, number, source, target, is_reply):
        try:
            while data := source.recv(65536):
                if number not in self.dead and not (is_reply and self.lose_replies):
                    target.sendall(data)
        except OSError:
            pass


@pytest.fixture
def wire(redis_url, monkeypatch):
    def only_this_computer(sock, address):
        assert address[0] == "127.0.0.1"
        return REAL_CONNECT(sock, address)

    monkeypatch.setattr(socket.socket, "connect", only_this_computer)
    monkeypatch.setattr(socket, "getaddrinfo", REAL_GETADDRINFO)
    monkeypatch.setattr(app_module, "REDIS_IDLE_SECONDS", 0.2)
    wire = Wire(int(redis_url.rsplit(":", 1)[1]))
    url = f"redis://127.0.0.1:{wire.listener.getsockname()[1]}/3"
    wire.storage = storage_from_string(url, **{**app_module.redis_options(url), "socket_timeout": 0.5})
    wire.storage.storage.flushdb()
    yield wire
    wire.listener.close()


def test_a_connection_that_died_while_idle_is_replaced_before_it_is_used(wire):
    assert wire.storage.incr("k", 60) == 1
    wire.dead.update(range(len(wire.clients)))
    time.sleep(0.3)
    started = time.time()
    assert wire.storage.incr("k", 60) == 2, "counted once, without an error"
    assert time.time() - started < 0.4, "without waiting for the dead connection"


def test_a_connection_that_redis_closed_is_replaced(wire):
    assert wire.storage.incr("k", 60) == 1
    for client in wire.clients:
        client.shutdown(socket.SHUT_RDWR)
    time.sleep(0.05)  # not idle for long
    assert wire.storage.incr("k", 60) == 2


def test_a_busy_connection_is_reused(wire):
    for expected in range(1, 6):
        assert wire.storage.incr("k", 60) == expected
    assert len(wire.clients) == 1


def test_a_count_with_a_lost_reply_is_never_sent_again(wire):
    """Redis may have counted already, so repeating the command could count twice."""
    assert wire.storage.incr("k", 60) == 1
    wire.lose_replies = True
    with pytest.raises((TimeoutError, ConnectionError)):
        wire.storage.incr("k", 60)
    wire.lose_replies = False
    assert wire.storage.incr("k", 60) == 3, "1, then 2 whose reply was lost, then 3"


def test_many_requests_after_a_quiet_period_are_all_counted_once(wire):
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: wire.storage.incr("k", 60), range(16)))
        wire.dead.update(range(len(wire.clients)))
        time.sleep(0.3)
        counts = list(pool.map(lambda _: wire.storage.incr("k", 60), range(16)))
    assert sorted(counts) == list(range(17, 33))


def test_failing_to_reconnect_is_an_error_and_recovers_later(wire):
    assert wire.storage.incr("k", 60) == 1
    port = wire.listener.getsockname()[1]
    wire.listener.close()
    wire.dead.update(range(len(wire.clients)))
    time.sleep(0.3)
    with pytest.raises((TimeoutError, ConnectionError)):
        wire.storage.incr("k", 60)
    wire.listener = socket.create_server(("127.0.0.1", port))
    threading.Thread(target=wire.accept, daemon=True).start()
    assert wire.storage.incr("k", 60) == 2


def test_the_app_uses_these_connections():
    options = app_module.redis_options("rediss://default:pw@x.upstash.io:6379")
    pool = storage_from_string("rediss://default:pw@x.upstash.io:6379", **options).storage.connection_pool
    connection = pool.make_connection()
    assert isinstance(pool, app_module.FreshConnectionPool)
    assert isinstance(connection, SSLConnection) and connection.cert_reqs == ssl.CERT_REQUIRED
    assert connection.retry.get_retries() == 0
    assert (connection.socket_timeout, connection.socket_connect_timeout) == (3, 3)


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


UPSTASH = "rediss://default:pw@x.upstash.io:6379"
OFF = ("memory://", False)


@pytest.mark.parametrize("urls, local, expected", [
    ([UPSTASH, None], False, (UPSTASH, True)),
    ([None, UPSTASH], False, (UPSTASH, True)),
    ([f" {UPSTASH}\n", None], False, (UPSTASH, True)),
    # Upstash always encrypts, so its address is upgraded if it is given without encryption.
    (["redis://default:pw@x.upstash.io:6379", None], False, (UPSTASH, True)),
    (["redis://default:pw@x.upstash.io:6379", None], True, (UPSTASH, True)),
    # An unusable first address does not hide a good second one.
    (["redis://default:pw@other.example:6379", UPSTASH], False, (UPSTASH, True)),
    (["redis://127.0.0.1:6379", None], False, ("redis://127.0.0.1:6379", True)),
    # Anything else would send the password unencrypted, or is not a Redis address.
    (["redis://default:pw@other.example:6379", None], False, OFF),
    (["redis://default:pw@x.upstash.io.evil.example:6379", None], False, OFF),
    (["redis://default:pw@evilupstash.io:6379", None], False, OFF),
    (["redis://x.upstash.io:pw@other.example:6379", None], False, OFF),
    (["https://x.upstash.io", None], False, OFF),
    (["memory://", None], False, OFF),
    (["rediss://default:p/w@x.upstash.io:6379", None], False, OFF),
    (["rediss://[broken", None], False, OFF),
    (["rediss://", None], False, OFF),
    (["", " "], False, OFF),
    ([None, None], False, OFF),
    # Only local development may count in memory, and only if no address was given.
    ([None, None], True, ("memory://", True)),
    (["redis://default:pw@other.example:6379", None], True, OFF),
])
def test_where_limits_are_counted(urls, local, expected):
    assert app_module.choose_limit_storage(urls, local) == expected


@pytest.mark.parametrize("given", [UPSTASH, "redis://default:pw@x.upstash.io:6379"])
def test_the_connection_is_encrypted_and_the_server_is_verified(given):
    url, ready = app_module.choose_limit_storage([given], False)
    connection = storage_from_string(url, **app_module.redis_options(url)).storage.connection_pool.make_connection()
    assert ready and isinstance(connection, SSLConnection)
    assert connection.cert_reqs == ssl.CERT_REQUIRED
    assert connection.check_hostname is True
    assert (connection.host, connection.port, connection.username) == ("x.upstash.io", 6379, "default")


def test_a_server_with_an_untrusted_certificate_never_gets_the_password():
    """An imposter that does not finish the encrypted handshake must not receive anything readable."""
    received = []
    imposter = socket.create_server(("127.0.0.1", 0))

    def listen():
        connection, _ = imposter.accept()
        received.append(connection.recv(4096))
        connection.close()

    listener = threading.Thread(target=listen)
    listener.start()
    code = ("import sys; from limits.storage import storage_from_string as s\n"
            "try: s(sys.argv[1], socket_timeout=3).incr('k', 60)\nexcept Exception as e: print(type(e).__name__)")
    port = imposter.getsockname()[1]
    done = subprocess.run([sys.executable, "-c", code, f"rediss://default:secret-password@127.0.0.1:{port}"],
                          capture_output=True, text=True, timeout=30)
    listener.join(5)
    imposter.close()
    assert "ConnectionError" in done.stdout
    assert received[0][:1] == b"\x16", "the first bytes start an encrypted handshake"
    assert b"secret-password" not in received[0]
