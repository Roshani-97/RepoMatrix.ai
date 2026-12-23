import json
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
INDEX = BACKEND / "public" / "index.html"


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


def test_the_page_does_not_mention_the_secret():
    assert not re.search(r"origin.?secret", INDEX.read_text(encoding="utf-8"), re.IGNORECASE)


def test_the_example_settings_contain_no_usable_secret():
    example = (BACKEND / ".env.example").read_text(encoding="utf-8")
    assert "ORIGIN_SECRET" in example
    assert not re.search(r"^ORIGIN_SECRET=.", example, re.MULTILINE)


def test_only_the_page_is_published():
    """Vercel puts everything in public/ on the internet."""
    assert [path.name for path in (BACKEND / "public").rglob("*")] == ["index.html"]


def test_vercel_uses_the_stable_flask_setup():
    config = json.loads((BACKEND / "vercel.json").read_text(encoding="utf-8"))
    assert set(config) == {"$schema", "framework", "functions"}
    assert config["framework"] == "flask"
    assert set(config["functions"]) == {"app.py"}


def test_local_files_are_kept_out_of_the_deployment():
    config = json.loads((BACKEND / "vercel.json").read_text(encoding="utf-8"))
    excluded = config["functions"]["app.py"]["excludeFiles"].strip("{}").split(",")
    assert {"tests/**", ".env*"} <= set(excluded)
    ignored = (BACKEND / ".vercelignore").read_text(encoding="utf-8").split()
    assert {".env", "venv", "tests"} <= set(ignored)


def test_vercel_uses_the_python_version_the_dependencies_were_pinned_for():
    version = (BACKEND / ".python-version").read_text(encoding="utf-8")
    assert version.strip() == "3.12"
