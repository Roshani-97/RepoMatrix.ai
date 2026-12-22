import json
import re
from pathlib import Path

INDEX = Path(__file__).resolve().parents[2] / "frontend" / "index.html"


def test_flask_serves_the_frontend_locally(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"RepoMatrix" in response.data


def test_frontend_calls_the_api_with_relative_urls():
    html = INDEX.read_text(encoding="utf-8")
    assert "localhost" not in html
    for path in ("/api/commit", "/api/git-guide", "/api/issues"):
        assert f"fetch('{path}" in html or f"fetch(`{path}" in html


def test_health_reports_the_configured_model(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.get_json()["ai"] == "Groq (test-model)"


def test_vercel_forwards_the_api_and_adds_the_secret():
    config = json.loads((INDEX.parent / "vercel.json").read_text(encoding="utf-8"))
    assert set(config) == {"$schema", "framework", "routes"}
    [route] = config["routes"]
    assert route["src"] == "/api/(.*)"
    assert re.fullmatch(r"https://[a-z0-9-]+\.onrender\.com/api/\$1", route["dest"])
    # "set" replaces whatever the visitor sent. The value is only a reference to a Vercel setting.
    assert route["transforms"] == [{
        "type": "request.headers",
        "op": "set",
        "target": {"key": "x-origin-secret"},
        "args": "$ORIGIN_SECRET",
        "env": ["ORIGIN_SECRET"],
    }]


def test_only_api_addresses_are_forwarded():
    [route] = json.loads((INDEX.parent / "vercel.json").read_text(encoding="utf-8"))["routes"]
    forwarded = ["/api/health", "/api/commit", "/api/execute", "/api/git-guide", "/api/issues"]
    static = ["/", "/index.html", "/favicon.ico", "/style.css", "/images/api/logo.png", "/apiary", "/docs/api/x"]
    assert [path for path in forwarded + static if re.fullmatch(route["src"], path)] == forwarded


def test_the_page_does_not_mention_the_secret():
    assert not re.search(r"origin.?secret", INDEX.read_text(encoding="utf-8"), re.IGNORECASE)


def test_the_example_settings_contain_no_usable_secret():
    example = (INDEX.parents[1] / "backend" / ".env.example").read_text(encoding="utf-8")
    assert "ORIGIN_SECRET" in example
    assert not re.search(r"^ORIGIN_SECRET=.", example, re.MULTILINE)


def test_the_start_command_is_the_same_everywhere():
    command = "gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --timeout 120"
    assert (INDEX.parents[1] / "backend" / "Procfile").read_text(encoding="utf-8").strip() == f"web: {command}"
    readme = (INDEX.parents[1] / "README.md").read_text(encoding="utf-8")
    assert re.findall(r"gunicorn app:app[^`\n]*", readme) == [command]


def test_render_uses_the_python_version_the_dependencies_were_pinned_for():
    version = (INDEX.parents[1] / ".python-version").read_text(encoding="utf-8")
    assert version.strip() == "3.12"
