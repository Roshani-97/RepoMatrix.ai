"""What is different when the app runs on Vercel."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import app as app_module

BACKEND = Path(__file__).resolve().parents[1]
REDIS = "rediss://default:test-password@example.invalid:6379"


def visit(client, address, **headers):
    """Vercel sets REMOTE_ADDR to the visitor's address before calling Flask."""
    headers = {name.replace("_", "-"): value for name, value in headers.items()}
    return client.post("/api/commit", json={"url": "https://github.com/o/r"}, headers=headers,
                       environ_overrides={"REMOTE_ADDR": address}).status_code


# ── Who is the visitor ──

def test_each_visitor_has_their_own_limit(client):
    assert [visit(client, "1.1.1.1") for _ in range(6)] == [400] * 5 + [429]
    assert visit(client, "2.2.2.2") == 400


@pytest.mark.parametrize("secret", ["", "test-only-value-not-a-real-secret"])
def test_forwarding_headers_cannot_change_the_visitor(client, monkeypatch, secret):
    """Vercel's Python runtime lets X_Forwarded_For (underscores) overwrite X-Forwarded-For."""
    monkeypatch.setattr(app_module, "origin_secret", secret)
    results = [visit(client, "1.1.1.1", X_Forwarded_For=f"9.9.9.{n}", X_Real_Ip=f"9.9.9.{n}", Forwarded=f"for=9.9.9.{n}",
                     X_Vercel_Forwarded_For=f"9.9.9.{n}", X_Origin_Secret=secret) for n in range(6)]
    assert results[-1] == 429


@pytest.mark.parametrize("unusable", [None, "", "unknown", "9.9.9.9, 1.1.1.1", "1.1.1.1:443"])
def test_unusable_addresses_share_one_limit(client, unusable):
    assert [visit(client, unusable) for _ in range(6)][-1] == 429
    assert visit(client, "1.1.1.1") == 400


# ── Other websites ──

@pytest.mark.parametrize("path", ["/api/commit", "/api/execute", "/api/git-guide"])
def test_other_websites_cannot_use_the_api_from_a_browser(client, path):
    origin = {"Origin": "https://evil.example"}
    preflight = client.options(path, headers={**origin, "Access-Control-Request-Method": "POST",
                                              "Access-Control-Request-Headers": "content-type"})
    assert not [name for name in preflight.headers.keys() if name.lower().startswith("access-control")]
    # A browser sends these types without asking first, so they must not be accepted as JSON.
    for content_type in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data"):
        body = '{"url": "https://github.com/o/r/commit/abc1234"}'
        assert client.post(path, data=body, content_type=content_type, headers=origin).status_code == 400


# ── Which deployments may use the keys ──

def start(**env):
    """Import the app the way Vercel does, and report what it would use."""
    clean = {name: value for name, value in os.environ.items() if name in ("SYSTEMROOT", "PATH", "TEMP", "HOME")}
    keys = {name: "test-key" for name in ("GITHUB_TOKEN", "GROQ_API_KEY", "TAVILY_API_KEY", "E2B_API_KEY")}
    code = ("import json, app as a; print(json.dumps({'keys': [bool(k) for k in (a.github_token, a.groq_client, "
            "a.tavily_client, a.e2b_key)], 'ready': a.limits_ready, 'vercel': a.on_vercel}))")
    settings = {**clean, **keys, "REDIS_URL": REDIS,
                "PYTHONPATH": str(BACKEND), "PYTHONDONTWRITEBYTECODE": "1", **env}
    done = subprocess.run([sys.executable, "-c", code], env=settings, capture_output=True, text=True, timeout=40)
    assert "test-password" not in done.stdout + done.stderr
    return json.loads(done.stdout.splitlines()[-1])


@pytest.mark.parametrize("vercel, render, local, allowed", [
    ("production", False, False, True),
    ("preview", False, False, False),
    ("development", False, False, False),
    ("Production ", False, False, False),
    (None, False, False, False),
    (None, False, True, True),
    (None, True, False, True),
])
def test_where_secrets_may_be_used(monkeypatch, vercel, render, local, allowed):
    monkeypatch.setattr(app_module, "vercel_env", vercel)
    monkeypatch.setattr(app_module, "on_render", render)
    monkeypatch.setattr(app_module, "running_locally", local)
    monkeypatch.setenv("SOME_KEY", "value")
    assert app_module.secret("SOME_KEY") == ("value" if allowed else None)


def test_a_real_start_in_production_and_in_a_preview():
    with ThreadPoolExecutor() as pool:
        production = pool.submit(start, VERCEL_ENV="production")
        renamed = pool.submit(start, VERCEL_ENV="production", REDIS_URL="", KV_URL=REDIS)
        broken = pool.submit(start, VERCEL_ENV="production", REDIS_URL="rediss://default:test-password/x@example.invalid:6379")
        preview = pool.submit(start, VERCEL_ENV="preview")
    assert production.result() == {"keys": [True] * 4, "ready": True, "vercel": True}
    assert broken.result()["ready"] is False, "a bad address switches the API off without showing the password"
    assert renamed.result()["ready"] is True, "the Marketplace may call it KV_URL"
    assert preview.result() == {"keys": [False] * 4, "ready": False, "vercel": True}
