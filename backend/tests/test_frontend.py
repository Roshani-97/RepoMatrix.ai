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


def test_vercel_config_has_only_valid_fields_and_forwards_the_api():
    config = json.loads((INDEX.parent / "vercel.json").read_text(encoding="utf-8"))
    assert set(config) <= {"$schema", "framework", "rewrites"}
    assert len(config["rewrites"]) == 1
    rewrite = config["rewrites"][0]
    assert rewrite["source"] == "/api/(.*)"
    assert re.fullmatch(r"https://[a-z0-9-]+\.onrender\.com/api/\$1", rewrite["destination"])


def test_render_uses_the_python_version_the_dependencies_were_pinned_for():
    version = (INDEX.parents[1] / ".python-version").read_text(encoding="utf-8")
    assert version.strip() == "3.12"
