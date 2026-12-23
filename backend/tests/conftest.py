import os
import socket
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Set dummy keys before app.py is imported. load_dotenv() never overrides existing
# variables, so tests cannot pick up the real keys from backend/.env.
for name in ("GITHUB_TOKEN", "GROQ_API_KEY", "TAVILY_API_KEY", "E2B_API_KEY"):
    os.environ[name] = "test-key"
os.environ["GROQ_MODEL"] = "test-model"
os.environ["GROQ_REASONING_EFFORT"] = "low"
for name in ("ALLOWED_ORIGINS", "ORIGIN_SECRET", "RENDER", "DAILY_ANALYSIS_LIMIT", "DAILY_GUIDE_LIMIT", "DAILY_RUN_LIMIT",
             "REDIS_URL", "KV_URL"):
    os.environ[name] = ""
os.environ["VERCEL_ENV"] = "production"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as app_module  # noqa: E402

# Without Redis the app refuses to work outside development. These tests count in memory;
# test_redis.py tests the real counting.
app_module.limits_ready = True


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail any test that forgets to mock an external service."""
    def blocked(*args, **kwargs):
        raise RuntimeError("Tests must not use the network")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


@pytest.fixture(autouse=True)
def fresh_memory():
    app_module.limiter.reset()
    app_module.recent.clear()


@pytest.fixture
def client():
    return app_module.app.test_client()


def github_file(name="a.py", patch="@@ -1 +1 @@\n+x = 1"):
    return MagicMock(filename=name, status="modified", additions=1, deletions=0, patch=patch)


@pytest.fixture
def commit(monkeypatch):
    """The commit GitHub returns. Tests change its files and message."""
    fake = MagicMock()
    fake.get_repo.return_value.private = False
    fake.get_repo.return_value.id = 1
    fake.get_repo.return_value.get_git_commit.side_effect = lambda sha: MagicMock(sha=sha)
    result = fake.get_repo.return_value.get_commit.return_value
    result.sha = "abc1234def"
    result.commit.message = "Fix it"
    result.commit.author.name = "Ada"
    result.commit.author.date = datetime(2026, 5, 1)
    result.stats.additions, result.stats.deletions = 1, 0
    result.files = [github_file()]
    result.get_commit = fake.get_repo.return_value.get_commit
    monkeypatch.setattr(app_module, "g", fake)
    return result


@pytest.fixture
def prompts(monkeypatch):
    sent = []

    def ask(prompt, temperature):
        sent.append(prompt)
        return "PROBLEM: a\nTHINKING: b\nBUG_BEFORE: Yes c\nSTILL_RELEVANT: Yes d\nLESSON: e"

    monkeypatch.setattr(app_module, "ask_groq", ask)
    return sent
