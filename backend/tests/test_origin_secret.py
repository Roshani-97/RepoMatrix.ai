"""Only requests forwarded by Vercel, which knows the shared secret, may use the API."""
from unittest.mock import MagicMock

import pytest

import app as app_module

SECRET = "test-only-value-not-a-real-secret"
RENDER_PROXY = "10.0.0.1"  # on Render every request seems to come from its proxy
NOT_A_COMMIT = {"url": "https://github.com/o/r"}  # accepted by the gate, then refused with a 400

API = [
    ("POST", "/api/commit"),
    ("POST", "/api/execute"),
    ("POST", "/api/git-guide"),
    ("GET", "/api/issues"),
]


@pytest.fixture(autouse=True)
def deployed(monkeypatch):
    monkeypatch.setattr(app_module, "on_render", True)
    monkeypatch.setattr(app_module, "origin_secret", SECRET)


@pytest.fixture
def send(client):
    def send(method="POST", path="/api/commit", **headers):
        headers = {name.replace("_", "-"): value for name, value in headers.items()}
        body = NOT_A_COMMIT if method == "POST" else None
        return client.open(path, method=method, json=body, headers=headers,
                           environ_base={"REMOTE_ADDR": RENDER_PROXY})
    return send


def from_vercel(send, visitor, **extra):
    return send(X_Origin_Secret=SECRET, X_Vercel_Forwarded_For=visitor, **extra).status_code


# ── The gate ──

@pytest.mark.parametrize("method, path", API)
def test_requests_without_the_secret_are_refused(send, method, path):
    response = send(method, path)
    assert response.status_code == 403
    assert response.get_json()["success"] is False


@pytest.mark.parametrize("method, path", API)
@pytest.mark.parametrize("wrong", ["", " ", "wrong", SECRET[:-1], SECRET + "x", SECRET.upper(),
                                   f"{SECRET},{SECRET}", f"wrong, {SECRET}", "s\u00e9cret"])
def test_requests_with_a_wrong_secret_are_refused(send, method, path, wrong):
    assert send(method, path, X_Origin_Secret=wrong).status_code == 403


@pytest.mark.parametrize("method, path", API)
def test_the_correct_secret_lets_the_request_through(send, method, path):
    response = send(method, path, X_Origin_Secret=SECRET, X_Vercel_Forwarded_For="1.1.1.1")
    assert response.status_code == 400, "past the gate, stopped by normal input checks"


def test_a_real_analysis_works_with_the_secret(client, commit, prompts, monkeypatch):
    monkeypatch.setattr(app_module, "tavily_client", None)
    response = client.post("/api/commit", json={"url": "https://github.com/o/r/commit/abc1234"},
                           headers={"X-Origin-Secret": SECRET, "X-Vercel-Forwarded-For": "1.1.1.1"})
    assert response.status_code == 200 and response.get_json()["success"] is True


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_the_health_check_needs_no_secret(client, method):
    assert client.open("/api/health", method=method).status_code == 200


@pytest.mark.parametrize("path", ["/api/health/", "/api/health/../commit", "/api//commit", "/API/commit",
                                  "/api/commit/", "/api/unknown", "/static/app.py"])
def test_no_other_address_slips_past_the_gate(client, path):
    assert client.post(path, json=NOT_A_COMMIT).status_code in (308, 403)


def test_every_other_route_is_protected_by_default(client):
    public = {"health", "frontend"}
    assert set(app_module.PUBLIC_ENDPOINTS) == public
    for rule in app_module.app.url_map.iter_rules():
        if rule.endpoint not in public:
            method = "POST" if "POST" in rule.methods else "GET"
            path = rule.rule.replace("<path:filename>", "x")
            assert client.open(path, method=method).status_code == 403, rule.rule


# ── Configuration ──

def test_render_refuses_everything_if_the_secret_is_not_set(send, client, monkeypatch):
    monkeypatch.setattr(app_module, "origin_secret", "")
    assert send().status_code == 403
    assert send(X_Origin_Secret="").status_code == 403
    assert client.get("/api/health").status_code == 200


def test_local_development_needs_no_secret(send, monkeypatch):
    monkeypatch.setattr(app_module, "on_render", False)
    monkeypatch.setattr(app_module, "origin_secret", "")
    assert send().status_code == 400


# ── Client-supplied headers ──

@pytest.mark.parametrize("header", ["X-Forwarded-For", "X-Vercel-Forwarded-For", "X-Real-Ip", "X-Vercel-Id",
                                    "X-Forwarded-Host", "Origin", "Referer", "Authorization"])
def test_other_headers_do_not_replace_the_secret(send, header):
    assert send(**{header: SECRET}).status_code == 403


def test_refused_requests_do_not_use_up_a_visitors_limit(send):
    for _ in range(20):
        assert send(X_Vercel_Forwarded_For="1.1.1.1").status_code == 403
    assert from_vercel(send, "1.1.1.1") == 400


# ── Whose limit is counted ──

def test_each_visitor_has_their_own_limit(send):
    assert [from_vercel(send, "1.1.1.1") for _ in range(6)] == [400] * 5 + [429]
    assert from_vercel(send, "2.2.2.2") == 400
    assert from_vercel(send, "2001:db8::1") == 400


def test_a_visitor_cannot_change_identity_with_other_headers(send):
    results = [from_vercel(send, "1.1.1.1", X_Forwarded_For=f"9.9.9.{n}", X_Real_Ip=f"9.9.9.{n}") for n in range(6)]
    assert results[-1] == 429


@pytest.mark.parametrize("unusable", [lambda n: "", lambda n: f"not-an-address-{n}", lambda n: f"9.9.9.{n}, 1.1.1.1"])
def test_visitors_without_a_usable_address_share_one_limit(send, unusable):
    results = [from_vercel(send, unusable(n)) for n in range(6)]
    assert results[-1] == 429


# ── The secret stays secret ──

@pytest.mark.parametrize("sent", [SECRET, "wrong-guess-value"])
@pytest.mark.parametrize("fails", [False, True])
def test_the_secret_never_appears_in_responses_or_logs(client, caplog, monkeypatch, sent, fails):
    caplog.set_level("DEBUG")
    if fails:
        monkeypatch.setattr(app_module, "load_commit", MagicMock(side_effect=RuntimeError("crash")))
    paths = ["/api/commit", "/api/execute", "/api/git-guide", "/api/issues", "/api/health", "/", "/api/unknown"]
    for path in paths:
        for method in ("GET", "POST"):
            response = client.open(path, method=method, headers={"X-Origin-Secret": sent},
                                   json={"url": "https://github.com/o/r/commit/abc1234"} if method == "POST" else None)
            shown = response.get_data(as_text=True) + str(response.headers)
            assert SECRET not in shown and sent not in shown
    assert SECRET not in caplog.text and sent not in caplog.text


def test_the_comparison_is_constant_time(send, monkeypatch):
    compare = MagicMock(return_value=False)
    monkeypatch.setattr(app_module.hmac, "compare_digest", compare)
    assert send(X_Origin_Secret=SECRET).status_code == 403
    compare.assert_called_once_with(SECRET.encode(), SECRET.encode())
