"""Unitários do sync de chaves do catálogo com o LiteLLM (task 5.1)."""

import threading
import time
from types import SimpleNamespace

import httpx
import pytest

from appaiforge.services import litellm_sync
from appaiforge.services.litellm_sync import deployments_for


def test_deployments_glm_usa_rota_openai_compatible():
    provider = {
        "id": "glm", "provider_id": "zhipuai", "kind": "native",
        "base_url": None, "models": ["glm-4.6"],
    }
    dep = deployments_for(provider, "chave-glm")[0]
    assert dep["model_name"] == "zhipuai/glm-4.6"
    assert dep["litellm_params"]["model"] == "openai/glm-4.6"
    assert dep["litellm_params"]["api_base"].endswith("/v4")
    assert dep["litellm_params"]["api_key"] == "chave-glm"
    assert dep["model_info"]["id"] == "aidb:zhipuai/glm-4.6"


def test_deployments_openrouter_nativo():
    provider = {
        "id": "openrouter", "provider_id": "openrouter", "kind": "native",
        "base_url": None, "models": ["openai/gpt-4o"],
    }
    dep = deployments_for(provider, "chave-or")[0]
    assert dep["model_name"] == "openrouter/openai/gpt-4o"
    assert dep["litellm_params"] == {"model": "openrouter/openai/gpt-4o", "api_key": "chave-or"}


def test_deployments_openai_compatible_usa_base_url():
    provider = {
        "id": "minha-ia", "provider_id": "minha-ia", "kind": "openai-compatible",
        "base_url": "https://api.minha.ai/v1", "models": ["m2"],
    }
    dep = deployments_for(provider, "chave-custom")[0]
    assert dep["model_name"] == "minha-ia/m2"
    assert dep["litellm_params"]["model"] == "openai/m2"
    assert dep["litellm_params"]["api_base"] == "https://api.minha.ai/v1"


def test_deployments_anthropic_nativo():
    provider = {
        "id": "anthropic", "provider_id": "anthropic", "kind": "native",
        "base_url": None, "models": ["claude-3-5-sonnet-latest"],
    }
    dep = deployments_for(provider, "chave-anthropic")[0]
    assert dep["model_name"] == "anthropic/claude-3-5-sonnet-latest"
    assert dep["litellm_params"]["model"] == "anthropic/claude-3-5-sonnet-latest"
    assert "api_base" not in dep["litellm_params"]


# --- sincronização que insiste (change broker-no-chart) ----------------------------------------

@pytest.fixture()
def litellm(monkeypatch):
    """Um provedor com chave e um LiteLLM simulado: `respostas` dá o status de cada POST /model/new."""
    estado = SimpleNamespace(respostas=[], enviados=[], esperas=[])
    provedor = {"id": "openrouter", "provider_id": "openrouter", "kind": "native", "base_url": None, "models": ["m"]}

    def admin(method, path, json_body=None, timeout=10.0):
        if path != "/model/new":
            return httpx.Response(200)
        estado.enviados.append(json_body["model_name"])
        status = estado.respostas.pop(0) if estado.respostas else 200
        if status is None:
            raise httpx.ConnectError("fora do ar")
        return httpx.Response(status, text="api_key=segredo")

    monkeypatch.setattr(litellm_sync, "_enabled", lambda: True)
    monkeypatch.setattr(litellm_sync, "_admin", admin)
    monkeypatch.setattr(litellm_sync.catalog, "list_providers", lambda: [provedor])
    monkeypatch.setattr(litellm_sync.catalog, "get_provider", lambda _id: provedor)
    monkeypatch.setattr(litellm_sync.provider_keys, "_stored_key", lambda _id: "segredo")
    monkeypatch.setattr(litellm_sync.time, "sleep", estado.esperas.append)
    return estado


def _espera_terminar():
    limite = time.monotonic() + 5
    while litellm_sync._background is not None and time.monotonic() < limite:
        threading.Event().wait(0.01)
    assert litellm_sync._background is None


def test_insiste_ate_o_litellm_aceitar(litellm):
    litellm.respostas = [None, 503, 200]
    litellm_sync.sync_in_background()
    _espera_terminar()
    assert len(litellm.enviados) == 3
    assert litellm.esperas == [5.0, 10.0]


def test_recusa_do_litellm_nao_repete_nem_vaza_a_chave(litellm, caplog):
    litellm.respostas = [400]
    litellm_sync.sync_in_background()
    _espera_terminar()
    assert len(litellm.enviados) == 1 and litellm.esperas == []
    assert "HTTP 400" in caplog.text and "segredo" not in caplog.text


def test_pedido_durante_a_sincronizacao_nao_se_perde(litellm, monkeypatch):
    chamadas = []

    def sync_all():
        chamadas.append(1)
        if len(chamadas) == 1:
            litellm_sync.sync_in_background()  # chega com a thread ainda viva
        return True

    monkeypatch.setattr(litellm_sync, "sync_all", sync_all)
    litellm_sync.sync_in_background()
    _espera_terminar()
    assert len(chamadas) == 2


def test_broker_desligado_nao_inicia_nada(monkeypatch):
    monkeypatch.setattr(litellm_sync, "_enabled", lambda: False)
    litellm_sync.sync_in_background()
    assert litellm_sync._background is None
