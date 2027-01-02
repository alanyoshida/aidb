"""Unitários do sync de chaves do catálogo com o LiteLLM (task 5.1)."""

import threading
import time
from types import SimpleNamespace

import httpx
import pytest

from appaiforge.services import litellm_sync
from appaiforge.services.litellm_sync import deployments_for


def test_deployments_glm_usa_o_tipo_da_zai():
    """Como `openai/`, o LiteLLM recusa o `thinking` que o opencode envia ao GLM."""
    provider = {
        "id": "glm", "provider_id": "zhipuai", "kind": "native",
        "base_url": None, "models": ["glm-4.6"],
    }
    dep = deployments_for(provider, "chave-glm")[0]
    assert dep["model_name"] == "zhipuai/glm-4.6"
    assert dep["litellm_params"]["model"] == "zai/glm-4.6"
    # o raciocínio do Claude Code chega como `reasoning_effort`, que a Z.ai não aceita
    assert dep["litellm_params"]["additional_drop_params"] == ["reasoning_effort"]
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
    """Um provedor com chave e um LiteLLM simulado, que guarda os modelos em `modelos`. `respostas` dá o
    status de cada POST /model/new (None = sem conexão)."""
    estado = SimpleNamespace(respostas=[], enviados=[], esperas=[], modelos={}, apagar=200, em_uso={},
                             chaves={"openrouter": "segredo"}, sem_lista=False)
    estado.provedores = [
        {"id": "openrouter", "provider_id": "openrouter", "kind": "native", "base_url": None, "models": ["m"]},
    ]

    def admin(method, path, payload=None, timeout=10.0):
        if path == "/model/info" and estado.sem_lista and not estado.modelos:
            return httpx.Response(500)
        if path == "/model/info":
            return httpx.Response(200, json={"data": [{"model_info": i} for i in estado.modelos.values()]})
        if path == "/model/delete":
            if estado.apagar >= 500:
                return httpx.Response(estado.apagar)
            return httpx.Response(200 if estado.modelos.pop(payload["id"], None) else 400)
        estado.enviados.append(payload["model_name"])
        status = estado.respostas.pop(0) if estado.respostas else 200
        if status is None:
            raise httpx.ConnectError("fora do ar")
        if status == 200:
            estado.modelos[payload["model_info"]["id"]] = payload["model_info"]
        return httpx.Response(status, text="api_key=segredo")

    def chave(provider_id):
        valor = estado.chaves.get(provider_id)
        if isinstance(valor, Exception):
            raise valor
        return valor

    monkeypatch.setattr(litellm_sync, "_enabled", lambda: True)
    monkeypatch.setattr(litellm_sync, "_admin", admin)
    monkeypatch.setattr(litellm_sync.catalog, "list_providers", lambda: estado.provedores)
    monkeypatch.setattr(litellm_sync.provider_keys, "_stored_key", chave)
    monkeypatch.setattr(litellm_sync, "_models_in_use", lambda: estado.em_uso)
    monkeypatch.setattr(litellm_sync, "_wake",
                        SimpleNamespace(set=lambda: None, clear=lambda: None, wait=estado.esperas.append))
    return estado


def _outro(estado, modelos=("x",), chave="outra"):
    estado.provedores.append(
        {"id": "ia", "provider_id": "ia", "kind": "openai-compatible", "base_url": "http://ia/v1", "models": list(modelos)})
    estado.chaves["ia"] = chave


def test_so_mexe_no_que_mudou(litellm):
    _outro(litellm)
    assert litellm_sync.sync_all() and litellm_sync.sync_all()
    assert litellm.enviados == ["openrouter/m", "ia/x"]  # a segunda passada não troca nada

    litellm.provedores[1]["base_url"] = "http://ia-nova/v1"
    assert litellm_sync.sync_all()
    assert litellm.enviados[2:] == ["ia/x"]
    litellm.provedores[0]["models"] = ["m", "n"]  # "Buscar modelos"
    assert litellm_sync.sync_all()
    assert litellm.enviados[3:] == ["openrouter/n"]


def test_modelo_em_uso_fica_mesmo_fora_da_lista_do_provedor(litellm):
    litellm.em_uso = {"openrouter": {"m"}, "sem-chave": {"z"}}
    assert litellm_sync.sync_all()
    litellm.provedores[0]["models"] = ["novo"]
    assert litellm_sync.sync_all()
    assert set(litellm.modelos) == {"aidb:openrouter/m", "aidb:openrouter/novo"}


def test_litellm_sem_nenhum_modelo_recebe_o_primeiro(litellm):
    litellm.sem_lista = True
    litellm_sync.sync_in_background()
    _espera_terminar()
    assert litellm.enviados == ["openrouter/m"] and litellm.esperas == [5.0]


def test_pedido_novo_encurta_a_espera(litellm, monkeypatch):
    litellm.respostas = [503, 503, 503]
    respostas = iter([False, True, False])  # True: um pedido chegou durante a espera
    esperas = []

    def wait(segundos):
        esperas.append(segundos)
        return next(respostas)

    monkeypatch.setattr(litellm_sync, "_wake", SimpleNamespace(set=lambda: None, clear=lambda: None, wait=wait))
    litellm_sync.sync_in_background()
    _espera_terminar()
    assert esperas == [5.0, 10.0, 5.0]


def test_chave_mestra_nova_reenvia_tudo(litellm, monkeypatch):
    assert litellm_sync.sync_all()
    monkeypatch.setattr(litellm_sync.get_settings(), "litellm_api_key", "sk-nova")
    assert litellm_sync.sync_all()
    assert litellm.enviados == ["openrouter/m"] * 2


def test_chave_removida_sai_mesmo_com_o_litellm_fora_do_ar_na_hora(litellm):
    _outro(litellm)
    litellm.modelos["de-outro-uso"] = {"id": "de-outro-uso"}
    assert litellm_sync.sync_all()
    del litellm.chaves["openrouter"]  # chave removida
    litellm.provedores.pop()  # provedor excluído
    litellm.apagar = 503
    assert not litellm_sync.sync_all()
    litellm.apagar = 200
    assert litellm_sync.sync_all()
    assert list(litellm.modelos) == ["de-outro-uso"]  # só mexe no que é do portal


def test_provedor_com_problema_nao_trava_os_outros(litellm, caplog):
    assert litellm_sync.sync_all()
    litellm.chaves["openrouter"] = ValueError("segredo")  # a chave deixou de decifrar
    _outro(litellm, modelos=("x", "y"))
    litellm.respostas = [500, 200]
    assert not litellm_sync.sync_all()
    assert set(litellm.modelos) == {"aidb:openrouter/m", "aidb:ia/y"}
    assert "segredo" not in caplog.text
    litellm.enviados.clear()
    assert not litellm_sync.sync_all()
    assert litellm.enviados == ["ia/x"]  # repete só o que falta


def test_toda_mudanca_de_chave_ou_catalogo_sincroniza_em_segundo_plano(clean_db, monkeypatch):
    from appaiforge.services import catalog, provider_keys, systems
    from tests.conftest import admin_user

    pedidos = []
    monkeypatch.setattr(litellm_sync, "sync_in_background", lambda: pedidos.append(1))
    monkeypatch.setattr(litellm_sync, "_admin", lambda *_a, **_k: pytest.fail("a interface não espera o LiteLLM"))
    monkeypatch.setattr(systems, "_reprovision_async", lambda _id: None)
    admin = admin_user()
    catalog.create_provider("ia", "IA", "openai-compatible", base_url="http://ia/v1", actor=admin)
    for muda in (
        lambda: provider_keys.set_key("ia", "k", actor=admin),
        lambda: catalog.set_models("ia", ["a"], actor=admin),
        lambda: catalog.update_provider("ia", "IA", "http://nova/v1", actor=admin),
        lambda: systems.create_system(admin, "S", "sync-s", provider="ia", model="fora-da-lista"),
        lambda: systems.set_provider(systems.get_system_by_slug("sync-s").id, "ia", "outro", admin),
        lambda: provider_keys.remove_key("ia", actor=admin),
        lambda: catalog.delete_provider("ia", actor=admin),
    ):
        pedidos.clear()
        muda()
        assert pedidos == [1]
    assert litellm_sync._models_in_use()["ia"] == {"outro"}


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
