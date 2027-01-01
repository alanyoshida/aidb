"""Entrega de configuração e credencial ao gateway por rotas seladas (change
`gateway-credencial-sob-demanda`)."""

import json

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from appaiforge import api_gateway_key as key
from appaiforge import auth
from appaiforge.api_gateway_routes import router
from appaiforge.config import get_settings
from appaiforge.db import session_scope
from appaiforge.models import ExecutionMode, ExternalSecret, System, SystemStatus, UserType
from appaiforge.services import external_secrets as es
from appaiforge.services import gateway_delivery as delivery
from appaiforge.services.systems import create_system

VALOR = "sk-valor-super-secreto-123"
OUTRO_VALOR = "sk-valor-do-outro-sistema-456"
BASE = "/internal/api-gateway/v1/"


@pytest.fixture()
def ctx(clean_db, monkeypatch):
    monkeypatch.setattr(es, "refresh_gateways", lambda ids: None)
    monkeypatch.setattr(es, "_refresh_systems", lambda ids: None)
    admin = auth.create_user("admin@entrega.local", "pw", UserType.admin.value)
    owner = auth.create_user("dono@entrega.local", "pw", UserType.editor.value)
    x = create_system(owner, "Sistema X", "entrega-x")
    y = create_system(owner, "Sistema Y", "entrega-y")
    with session_scope() as s:
        for system in (x, y):
            s.get(System, system.id).execution_mode = ExecutionMode.sandboxed
    x.execution_mode = y.execution_mode = ExecutionMode.sandboxed

    def ligar(system, name, alias, value):
        sid = es.create_secret(name, "https://api.openai.com/v1", "Authorization", value,
                               header_prefix="Bearer ", actor=admin)["id"]
        gid = es.grant_secret(sid, system.id, 60, alias, actor=admin)["grant_id"]
        es.activate(system, gid, actor=owner)
        return sid, gid

    secret_id, grant_id = ligar(x, "OpenAI", "Open-AI", VALOR)
    ligar(y, "Outra", "outra", OUTRO_VALOR)
    yield {"admin": admin, "owner": owner, "x": x, "y": y, "secret_id": secret_id, "grant_id": grant_id,
           "kx": key.rotate(x.id), "ky": key.rotate(y.id)}
    get_settings.cache_clear()


@pytest.fixture()
def client(ctx):
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def post(client, rota, system, chave, payload):
    """Sela, envia e abre. Devolve (resposta HTTP, conteúdo aberto ou None)."""
    response = client.post(BASE + rota, content=key.seal(chave, payload),
                           headers={"x-aidb-apigw-system": system.id})
    if response.status_code != 200:
        return response, None
    return response, json.loads(Fernet(chave).decrypt(response.content))


def pedir(client, ctx, rota, **campos):
    return post(client, rota, ctx["x"], ctx["kx"], {"nonce": "n1", "op": rota, **campos})


def test_config_traz_rotas_sem_valor(client, ctx):
    response, body = pedir(client, ctx, "config")
    assert response.status_code == 200
    assert body["nonce"] == "n1" and body["internet_enabled"] is True
    assert len(body["revision"]) == 64
    [route] = body["routes"]
    with session_scope() as s:
        secret = s.get(ExternalSecret, ctx["secret_id"])
        revision = f"{secret.id}:{secret.value_updated_at.isoformat()}"
    assert route == {
        "alias": "open_ai", "secret_name": "OpenAI", "base_url": "https://api.openai.com/v1",
        "header_name": "Authorization", "header_prefix": "Bearer ", "max_rpm": 60,
        "credential_revision": revision, "internal": False,
    }
    assert VALOR not in json.dumps(body)


def test_config_conhecida_responde_sem_mudanca(client, ctx):
    revision = pedir(client, ctx, "config")[1]["revision"]
    body = pedir(client, ctx, "config", known=revision)[1]
    assert body == {"nonce": "n1", "reply": "config", "unchanged": True}
    assert "routes" in pedir(client, ctx, "config", known="revisao-velha")[1]


def test_revisao_muda_com_valor_limite_destino_e_internet(ctx):
    sid = ctx["x"].id

    def editar(value=None, base_url="https://api.openai.com/v1"):
        es.update_secret(ctx["secret_id"], name="OpenAI", base_url=base_url, header_name="Authorization",
                         header_prefix="Bearer ", value=value, actor=ctx["admin"])

    def revisao():
        return delivery.config_for(sid)["revision"]

    seen = [revisao()]
    assert revisao() == seen[0]  # sem mudança, a revisão é estável
    editar(value="sk-novo")
    seen.append(revisao())
    es.set_limit(ctx["grant_id"], 7, actor=ctx["admin"])
    seen.append(revisao())
    editar(base_url="https://api.anthropic.com")
    seen.append(revisao())
    with session_scope() as s:
        s.get(System, sid).internet_enabled = False
    seen.append(revisao())
    assert len(set(seen)) == 5
    assert delivery.config_for(sid)["internet_enabled"] is False


def test_rota_marcada_enquanto_declarada(ctx, monkeypatch):
    sid = ctx["x"].id

    def declarar(itens):
        monkeypatch.setenv("APPAIFORGE_API_GATEWAY_INTERNAL_DESTINATIONS", json.dumps(itens))
        get_settings.cache_clear()

    declarar([{"host": "litellm.ia", "port": 4000, "scheme": "http"}])
    es.update_secret(ctx["secret_id"], name="OpenAI", base_url="http://litellm.ia:4000/v1",
                     header_name="Authorization", header_prefix="Bearer ", value=None, actor=ctx["admin"])
    declarada = delivery.config_for(sid)
    assert declarada["routes"][0]["internal"] is True

    declarar([])
    retirada = delivery.config_for(sid)
    assert retirada["routes"] == [{**declarada["routes"][0], "internal": False}]  # continua no catálogo
    assert retirada["revision"] != declarada["revision"]


def test_revisao_muda_quando_o_alias_passa_a_outro_segredo(ctx):
    sid = ctx["x"].id
    antes, cred_antes = delivery.config_for(sid), delivery.credential_for(sid, "open_ai")
    es.revoke_grant(ctx["grant_id"], actor=ctx["admin"])
    novo = es.create_secret("OpenAI 2", "https://api.openai.com/v1", "Authorization", "sk-novo",
                            header_prefix="Bearer ", actor=ctx["admin"])["id"]
    gid = es.grant_secret(novo, sid, 60, "Open-AI", actor=ctx["admin"])["grant_id"]
    es.activate(ctx["x"], gid, actor=ctx["owner"])

    depois, cred_depois = delivery.config_for(sid), delivery.credential_for(sid, "open_ai")
    assert depois["routes"][0]["alias"] == antes["routes"][0]["alias"] == "open_ai"
    assert cred_depois["value"] == "sk-novo" and cred_depois["revision"] != cred_antes["revision"]
    assert depois["routes"][0]["credential_revision"] == cred_depois["revision"]
    assert depois["revision"] != antes["revision"]


def test_sistema_apagado_depois_de_abrir_o_selo_e_401(client, ctx, monkeypatch):
    monkeypatch.setattr(delivery, "config_for", lambda system_id: None)
    response, _ = pedir(client, ctx, "config")
    assert response.status_code == 401


def test_config_e_credencial_de_sistema_inexistente(clean_db):
    assert delivery.config_for("inexistente") is None
    assert delivery.credential_for("inexistente", "openai") is None


def test_credencial_so_de_alias_ativo_do_proprio_sistema(client, ctx):
    response, body = pedir(client, ctx, "credential", alias="open_ai")
    assert response.status_code == 200
    assert body == {"nonce": "n1", "reply": "credential", "value": VALOR,
                    "revision": delivery.config_for(ctx["x"].id)["routes"][0]["credential_revision"],
                    "expires_in": None}
    indisponivel = {"nonce": "n1", "reply": "credential", "unavailable": True}
    response, body = pedir(client, ctx, "credential", alias="outra")  # alias do sistema Y
    assert response.status_code == 200 and body == indisponivel
    es.revoke_grant(ctx["grant_id"], actor=ctx["admin"])
    assert pedir(client, ctx, "credential", alias="open_ai")[1] == indisponivel


def test_pedido_selado_por_outro_sistema_e_401(client, ctx):
    pedido = {"nonce": "n", "op": "credential", "alias": "open_ai"}
    for system, chave in ((ctx["x"], ctx["ky"]), (ctx["y"], ctx["kx"])):
        response, _ = post(client, "credential", system, chave, pedido)
        assert response.status_code == 401
        assert VALOR.encode() not in response.content
    selado = key.seal(ctx["kx"], pedido)
    assert client.post(BASE + "credential", content=selado).status_code == 401  # sem o cabeçalho
    assert client.post(BASE + "credential", content=b"lixo",
                       headers={"x-aidb-apigw-system": ctx["x"].id}).status_code == 401


def test_corpo_da_resposta_nao_contem_valor_nem_chave(client, ctx):
    for rota, campos in (("config", {}), ("credential", {"alias": "open_ai"})):
        response, _ = pedir(client, ctx, rota, **campos)
        assert response.status_code == 200
        assert VALOR.encode() not in response.content
        assert ctx["kx"].encode() not in response.content


def test_resposta_usa_a_chave_que_abriu_o_pedido(client, ctx, keys):
    """Depois da troca da chave mestra, o gateway antigo só abre o que for selado com a chave dele."""
    keys("nova-chave-mestra", get_settings().secret_key)
    response, body = pedir(client, ctx, "credential", alias="open_ai")
    assert response.status_code == 200 and body["value"] == VALOR


def test_registro_vai_para_o_sistema_da_chave(client, ctx):
    call = {"alias": "open_ai", "method": "GET", "path": "/m", "outcome": "credential_unavailable",
            "system_id": ctx["y"].id}
    response, body = pedir(client, ctx, "calls", calls=[call], system_id=ctx["y"].id)
    assert response.status_code == 200
    assert body == {"nonce": "n1", "reply": "calls", "recorded": 1}
    assert [c["outcome"] for c in es.list_calls(ctx["x"].id)] == ["credential_unavailable"]
    assert es.list_calls(ctx["y"].id) == []


def test_desfecho_sem_credencial_tem_rotulo():
    from appaiforge.ui.external_apis_system import call_line

    line = call_line({"outcome": "credential_unavailable", "status": 503, "method": "GET", "path": "/",
                      "alias": "a", "duration_ms": 1, "created_at": "2026-12-31T10:00:00+00:00"})
    assert line.tag == "recusada: sem credencial" and line.severity == "danger"


def test_corpo_acima_de_1_mib_e_413(client, ctx):
    headers = {"x-aidb-apigw-system": ctx["x"].id}
    grande = b"a" * (1024 * 1024 + 1)
    assert client.post(BASE + "calls", content=grande, headers=headers).status_code == 413
    # sem Content-Length (envio em partes) o limite vale igual
    partes = (grande[i:i + 65536] for i in range(0, len(grande), 65536))
    response = client.post(BASE + "calls", content=partes, headers=headers)
    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    # exatamente 1 MiB passa do limite de tamanho e cai na conferência do selo
    assert client.post(BASE + "calls", content=grande[:-1], headers=headers).status_code == 401


@pytest.mark.parametrize("rota", ["config", "credential"])
def test_corpo_acima_de_4_kib_e_413_fora_do_registro(client, ctx, rota):
    headers = {"x-aidb-apigw-system": ctx["x"].id}
    assert client.post(BASE + rota, content=b"a" * 4097, headers=headers).status_code == 413
    assert client.post(BASE + rota, content=b"a" * 4096, headers=headers).status_code == 401
    assert client.post(BASE + "calls", content=b"a" * 4097, headers=headers).status_code == 401


@pytest.mark.parametrize("system_id", [None, "", "inexistente", "A" * 32, "0" * 31, "0" * 33, "0" * 32 + "\n",
                                       "é" * 32, "0" * 30_000])
def test_sistema_fora_do_formato_e_401_sem_ir_ao_banco(client, ctx, monkeypatch, system_id):
    consultas = []
    monkeypatch.setattr(key, "open_request", lambda *a: consultas.append(a))
    headers = {} if system_id is None else {"x-aidb-apigw-system": system_id.encode()}
    for rota in ("config", "credential", "calls"):
        assert client.post(BASE + rota, content=b"lixo", headers=headers).status_code == 401
    assert consultas == []
    client.post(BASE + "config", content=b"lixo", headers={"x-aidb-apigw-system": ctx["x"].id})
    assert len(consultas) == 1


def _pedir_tudo(client, ctx) -> list[int]:
    return [pedir(client, ctx, "config")[0].status_code,
            pedir(client, ctx, "credential", alias="open_ai")[0].status_code]


@pytest.mark.parametrize(("status", "esperado"), [
    (SystemStatus.provisioning, 200),  # a app pode chamar antes de o provisionamento terminar
    (SystemStatus.active, 200),
    (SystemStatus.error, 200),  # o monitor de saúde marca erro com o container no ar
    (SystemStatus.archived, 401),
])
def test_so_sistema_arquivado_deixa_de_receber(client, ctx, status, esperado):
    with session_scope() as s:
        s.get(System, ctx["x"].id).status = status
    assert _pedir_tudo(client, ctx) == [esperado] * 2


def test_sistema_com_agente_num_portal_de_producao_nao_recebe(client, ctx, monkeypatch):
    monkeypatch.setenv("APPAIFORGE_INSTALLATION_ROLE", "production")
    get_settings.cache_clear()
    assert _pedir_tudo(client, ctx) == [401, 401]
    with session_scope() as s:
        s.get(System, ctx["x"].id).kind = "deploy_only"
    assert _pedir_tudo(client, ctx) == [200, 200]


def test_leitura_para_ao_passar_do_limite():
    """O Content-Length pode mentir ou faltar: a leitura do corpo para no primeiro excesso."""
    import asyncio

    from appaiforge.api_gateway_routes import _MAX_CALLS_BODY, _read_limited

    lidos = []

    class Pedido:
        headers = {"content-length": "10"}

        async def stream(self):
            for _ in range(100):
                lidos.append(1)
                yield b"a" * 65536

    assert asyncio.run(_read_limited(Pedido(), _MAX_CALLS_BODY)) is None
    assert len(lidos) == 17  # 16 partes cabem em 1 MiB; a 17ª estoura e encerra


def test_pedido_de_uma_operacao_nao_vale_em_outra_rota(client, ctx):
    for op, rota in (("config", "credential"), ("credential", "calls"), ("calls", "config"), (None, "config")):
        response, _ = post(client, rota, ctx["x"], ctx["kx"],
                           {"nonce": "n", "op": op, "alias": "open_ai", "calls": []})
        assert response.status_code == 401, (op, rota)


@pytest.mark.parametrize(("rota", "payload"), [
    ("config", {"op": "config"}),
    ("credential", {"op": "credential", "nonce": "n"}),
    ("credential", {"op": "credential", "nonce": "n", "alias": 3}),
    ("calls", {"op": "calls", "nonce": "n", "calls": "x"}),
])
def test_pedido_incompleto_e_400(client, ctx, rota, payload):
    assert post(client, rota, ctx["x"], ctx["kx"], payload)[0].status_code == 400


def test_resposta_traz_reply_e_nao_op(client, ctx):
    for rota, campos in (("config", {}), ("credential", {"alias": "open_ai"}), ("calls", {"calls": []})):
        body = pedir(client, ctx, rota, **campos)[1]
        assert body["reply"] == rota and "op" not in body and body["nonce"] == "n1"
