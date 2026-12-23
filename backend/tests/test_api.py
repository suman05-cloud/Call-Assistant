import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app

TOKEN = "test-only-token-" * 4


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("ASSISTANT_API_TOKEN", TOKEN)
    monkeypatch.setenv("ASSISTANT_OWNER", "Suman")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3.5:9b")
    monkeypatch.setenv('DATABASE_PATH', str(tmp_path/'test.db'))
    with TestClient(app) as client:
        yield client


def test_health_is_not_claim_of_voice_readiness(client):
    assert client.get("/health").json() == {"status": "ok", "phase": "local-voice-prototype"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_private_routes_require_token(client, headers):
    for route in ["/models", "/assistant/status"]:
        assert client.get(route, headers=headers).status_code == 401


def test_assistant_defaults_off(client):
    result = client.get("/assistant/status", headers={"Authorization": f"Bearer {TOKEN}"})
    assert result.json()['owner'] == 'Suman'
    assert result.json()['enabled'] is False
    assert result.json()['automatic_sim_answering'] is False


@pytest.mark.parametrize("names,installed", [(["qwen3.5:9b"], True), (["other:latest"], False)])
def test_models_does_not_download_or_replace(client, names, installed):
    def handle(request):
        assert request.method == "GET" and request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": n} for n in names]})
    app.state.ollama = httpx.AsyncClient(transport=httpx.MockTransport(handle), base_url="http://local")
    result = client.get("/models", headers={"Authorization": f"Bearer {TOKEN}"})
    assert result.json()["installed"] == installed


def test_ollama_failure_is_reported(client):
    def handle(request):
        raise httpx.ConnectError("offline", request=request)
    app.state.ollama = httpx.AsyncClient(transport=httpx.MockTransport(handle), base_url="http://local")
    assert client.get("/models", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 503


def test_missing_secret_fails_startup(monkeypatch):
    monkeypatch.delenv("ASSISTANT_API_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="ASSISTANT_API_TOKEN"):
        with TestClient(app):
            pass
