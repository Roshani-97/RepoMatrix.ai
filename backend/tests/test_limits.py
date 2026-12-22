import pytest

import app as app_module


def visit(client, ip="1.1.1.1", path="/api/commit"):
    return client.post(path, json={"url": "https://github.com/o/r"}, environ_base={"REMOTE_ADDR": ip})


def test_a_visitor_is_limited_and_gets_a_friendly_message(client):
    statuses = [visit(client).status_code for _ in range(6)]
    assert statuses == [400] * 5 + [429]
    body = visit(client).get_json()
    assert body["success"] is False
    assert "Too many requests" in body["error"]


def test_paid_endpoints_share_one_allowance_per_visitor(client):
    for path in ("/api/commit", "/api/execute", "/api/git-guide", "/api/commit", "/api/execute"):
        assert visit(client, path=path).status_code == 400
    assert visit(client, path="/api/git-guide").status_code == 429


def test_visitors_do_not_affect_each_other(client):
    for _ in range(6):
        visit(client, ip="1.1.1.1")
    assert visit(client, ip="2.2.2.2").status_code == 400


def test_a_daily_total_protects_the_keys_even_if_addresses_change(client, monkeypatch):
    monkeypatch.setattr(app_module, "daily_total", "3 per day")
    statuses = [visit(client, ip=f"1.1.1.{n}").status_code for n in range(4)]
    assert statuses == [400, 400, 400, 429]


def test_a_blocked_visitor_cannot_use_up_the_daily_total(client, monkeypatch):
    monkeypatch.setattr(app_module, "daily_total", "10 per day")
    for _ in range(30):
        visit(client, ip="6.6.6.6")
    assert visit(client, ip="2.2.2.2").status_code == 400


def test_health_is_not_limited(client):
    assert all(client.get("/api/health").status_code == 200 for _ in range(40))


def test_forwarded_header_is_ignored_unless_a_proxy_is_trusted(client):
    for n in range(5):
        client.post("/api/commit", json={}, headers={"X-Forwarded-For": f"9.9.9.{n}"})
    assert client.post("/api/commit", json={}, headers={"X-Forwarded-For": "9.9.9.9"}).status_code == 429


def test_other_websites_are_not_allowed_by_default(client):
    response = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in response.headers


@pytest.mark.parametrize("origin, allowed", [
    ("https://mine.example", True),
    ("https://evil.example", False),
    ("https://mine.example.evil.example", False),
])
def test_only_configured_origins_are_allowed(origin, allowed):
    from flask import Flask
    other = Flask("cors-test")
    other.add_url_rule("/api/x", view_func=lambda: "ok")
    app_module.allow_origins(other, "https://mine.example, https://also-mine.example")
    response = other.test_client().get("/api/x", headers={"Origin": origin})
    assert (response.headers.get("Access-Control-Allow-Origin") == origin) is allowed
