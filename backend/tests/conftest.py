import os
import socket
import sys
from pathlib import Path

import pytest

# Set dummy keys before app.py is imported. load_dotenv() never overrides existing
# variables, so tests cannot pick up the real keys from backend/.env.
for name in ("GITHUB_TOKEN", "GROQ_API_KEY", "TAVILY_API_KEY", "E2B_API_KEY"):
    os.environ[name] = "test-key"
os.environ["GROQ_MODEL"] = "test-model"
os.environ["GROQ_REASONING_EFFORT"] = "low"
for name in ("ALLOWED_ORIGINS", "TRUSTED_PROXY_COUNT", "DAILY_REQUEST_LIMIT"):
    os.environ[name] = ""

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app as app_module  # noqa: E402


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail any test that forgets to mock an external service."""
    def blocked(*args, **kwargs):
        raise RuntimeError("Tests must not use the network")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


@pytest.fixture(autouse=True)
def fresh_limits():
    app_module.limiter.reset()


@pytest.fixture
def client():
    return app_module.app.test_client()
