"""Segredos externos: catálogo, validação, autorização, ativação, avisos, auditoria, o que o
provisionamento entrega e o registro de chamadas (change gateway-de-segredos-externos, tasks 1.1,
2.1, 2.2, 3.1-3.4, 5.1, 5.2 e 5.4)."""

import hashlib
import json
import threading
from datetime import timedelta

import pytest
from sqlalchemy import select
from tests.conftest import ca_pem

from appaiforge import api_gateway_key, auth
from appaiforge.config import get_settings
from appaiforge.db import session_scope
from appaiforge.models import (
    ExecutionMode,
    ExternalApiCall,
    ExternalSecret,
    ExternalSecretGrant,
    ManagementAudit,
    System,
    SystemStatus,
    UserType,
)
from appaiforge.services import external_secrets as es
from appaiforge.services import gateway_delivery
from appaiforge.services.systems import NotPermitted, create_system

VALOR = "sk-teste-valor-super-secreto-123"
REFRESH_GATEWAYS = es.refresh_gateways  # a função de verdade, que a fixture `refreshes` substitui


@pytest.fixture()
def refreshes(monkeypatch):
    calls = {"systems": [], "gateways": []}
    monkeypatch.setattr(es, "_refresh_systems", lambda ids: calls["systems"].append(list(ids)))
    monkeypatch.setattr(es, "refresh_gateways", lambda ids: calls["gateways"].append(list(ids)))
    return calls


@pytest.fixture()
def ctx(clean_db, refreshes):
    admin = auth.create_user("adm@seg.local", "pw", UserType.admin.value)
    owner = auth.create_user("dono@seg.local", "pw", UserType.editor.value)
    other = auth.create_user("outro@seg.local", "pw", UserType.editor.value)
    x = create_system(owner, "Sistema X", "seg-x")
    y = create_system(other, "Sistema Y", "seg-y")
    for sys_ in (x, y):
        _set_mode(sys_, ExecutionMode.sandboxed)
    return {"admin": admin, "owner": owner, "other": other, "x": x, "y": y, "refreshes": refreshes}


def _set_mode(system, mode) -> None:
    with session_scope() as s:
        s.get(System, system.id).execution_mode = mode
    system.execution_mode = mode


def _secret(ctx, name="OpenAI", url="https://api.openai.com", **kw) -> str:
    return es.create_secret(name, url, "Authorization", VALOR, header_prefix="Bearer ",
                            description="LLM", actor=ctx["admin"], **kw)["id"]


def _resumo(env: dict) -> str:
    """O que o rótulo `appaiforge.apigw-config` deve trazer: a imagem e o ambiente sem a chave."""
    conteudo = {k: v for k, v in env.items() if k != "APPAIFORGE_API_GATEWAY_KEY"}
    conteudo["image"] = get_settings().base_image
    return hashlib.sha256(json.dumps(conteudo, sort_keys=True).encode()).hexdigest()[:16]


def _grant(ctx, secret_id, system, rpm=60, alias=None) -> str:
    alias = es.suggest_alias_for(secret_id, system.id) if alias is None else alias
    return es.grant_secret(secret_id, system.id, rpm, alias, actor=ctx["admin"])["grant_id"]


def _routes(system) -> list[dict]:
    return gateway_delivery.config_for(system.id)["routes"]


def _audit_details() -> list[tuple[str, dict]]:
    with session_scope() as s:
        return [(a.action, a.details) for a in s.execute(select(ManagementAudit)).scalars()]


# --- 1.1 modelo ----------------------------------------------------------------------------------

def test_indice_recusa_dois_alias_ativos_iguais_no_mesmo_sistema(ctx):
    from sqlalchemy.exc import IntegrityError

    a, b = _secret(ctx, "A"), _secret(ctx, "B")
    with pytest.raises(IntegrityError):
        with session_scope() as s:
            for sid in (a, b):
                s.add(ExternalSecretGrant(secret_id=sid, system_id=ctx["x"].id, max_rpm=10, active=True,
                                          alias="api", alias_key="API"))


# --- 2.1 catálogo --------------------------------------------------------------------------------

def test_admin_cadastra_e_valor_fica_cifrado(ctx):
    sid = _secret(ctx)
    with session_scope() as s:
        row = s.get(ExternalSecret, sid)
        assert row.value_encrypted != VALOR and VALOR not in row.value_encrypted
    listed = es.list_secrets(ctx["admin"])
    assert listed[0]["name"] == "OpenAI" and listed[0]["base_url"] == "https://api.openai.com"
    assert VALOR not in json.dumps(listed)


def test_nome_duplicado_recusado(ctx):
    _secret(ctx)
    with pytest.raises(es.SecretExists):
        _secret(ctx)


@pytest.mark.parametrize("who", ["owner", "other"])
def test_quem_nao_e_admin_nao_gere(ctx, who):
    with pytest.raises(NotPermitted):
        es.create_secret("X", "https://api.x.com", "Authorization", VALOR, actor=ctx[who])
    with pytest.raises(NotPermitted):
        es.list_secrets(ctx[who])


def test_db_manager_que_nao_e_admin_nao_gere(ctx):
    dba = auth.create_user("dba@seg.local", "pw", UserType.editor.value)
    dba.db_manager = True
    with pytest.raises(NotPermitted):
        es.create_secret("X", "https://api.x.com", "Authorization", VALOR, actor=dba)


def test_valor_fora_da_auditoria_e_detalhes_sobrevivem_ao_saneador(ctx):
    sid = _secret(ctx)
    es.update_secret(sid, name="OpenAI", base_url="https://api.openai.com", header_name="Authorization",
                     header_prefix="Bearer ", value="novo-valor-secreto-456", actor=ctx["admin"])
    entries = [(a, d) for a, d in _audit_details() if a.startswith("external_secret.")]
    assert [a for a, _ in entries] == ["external_secret.create", "external_secret.rotate"]
    for _, details in entries:
        assert details["nome"] == "OpenAI" and details["destino"] == "https://api.openai.com"
        assert VALOR not in json.dumps(details) and "novo-valor" not in json.dumps(details)


def test_edicao_sem_valor_mantem_o_atual_e_troca_alcanca_os_sistemas(ctx):
    sid = _secret(ctx)
    gid = _grant(ctx, sid, ctx["x"])
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    ctx["refreshes"]["gateways"].clear()
    es.update_secret(sid, name="OpenAI", base_url="https://api.openai.com", header_name="Authorization",
                     header_prefix="Bearer ", description="outra descrição", value="", actor=ctx["admin"])
    assert gateway_delivery.credential_for(ctx["x"].id, "openai")["value"] == VALOR
    assert ctx["refreshes"]["gateways"] == []  # só a descrição mudou: nada a reaplicar
    es.update_secret(sid, name="OpenAI", base_url="https://api.openai.com", header_name="Authorization",
                     header_prefix="Bearer ", value="valor-trocado-789", actor=ctx["admin"])
    assert gateway_delivery.credential_for(ctx["x"].id, "openai")["value"] == "valor-trocado-789"
    assert ctx["refreshes"]["gateways"] == [[ctx["x"].id]]


def test_excluir_segredo_nao_recria_o_sistema(ctx):
    sid = _secret(ctx)
    gid = _grant(ctx, sid, ctx["x"])
    _grant(ctx, sid, ctx["y"])
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    assert [u["slug"] for u in es.systems_using(sid)] == ["seg-x", "seg-y"]
    ctx["refreshes"]["systems"].clear()
    es.delete_secret(sid, actor=ctx["admin"])
    assert es.list_secrets(ctx["admin"]) == []
    assert _routes(ctx["x"]) == []
    assert ctx["refreshes"]["systems"] == []
    assert ctx["refreshes"]["gateways"] == [[ctx["x"].id]]  # só quem tinha ativo
    notices = es.list_notices(ctx["x"].id)
    assert notices[0]["kind"] == "deleted" and notices[0]["alias"] == "openai"
    assert es.list_notices(ctx["y"].id) == []


# --- 2.2 validação -------------------------------------------------------------------------------

@pytest.mark.parametrize("url,ok", [
    ("https://api.openai.com", "https://api.openai.com"),
    ("https://api.openai.com/", "https://api.openai.com"),
    ("https://api.exemplo.com:8443/v1/", "https://api.exemplo.com:8443/v1"),
    ("https://api.exemplo.com:443/v1", "https://api.exemplo.com/v1"),
])
def test_destino_valido_e_normalizado(url, ok):
    assert es.validate_base_url(url, allow_private=False) == ok


@pytest.mark.parametrize("url", [
    "http://api.exemplo.com",               # sem TLS
    "https://usuario:senha@api.exemplo.com",  # credencial embutida
    "https://api.exemplo.com?x=1",          # query
    "https://127.0.0.1",
    "https://10.0.0.5",
    "https://192.168.1.10",
    "https://169.254.169.254",
    "https://[::1]",
    "https://[fd00::1]",
    "https://localhost",
    "https://app.localhost",
    "https://metadata.google.internal",
    "https://postgres",                     # nome sem domínio: serviço da rede interna
    "https://api.exemplo.com/../x",
    "ftp://api.exemplo.com",
    "",
])
def test_destino_recusado(url):
    with pytest.raises(es.InvalidSecret):
        es.validate_base_url(url, allow_private=False)


def test_allow_private_aceita_rede_privada_e_nome_sem_dominio_mas_nunca_loopback():
    assert es.validate_base_url("https://api-echo:8443", allow_private=True) == "https://api-echo:8443"
    assert es.validate_base_url("https://10.0.0.5", allow_private=True) == "https://10.0.0.5"
    for url in ("https://127.0.0.1", "https://169.254.169.254", "https://localhost", "http://10.0.0.5",
                "http://api-echo:8443"):
        with pytest.raises(es.InvalidSecret):
            es.validate_base_url(url, allow_private=True)


def test_segredo_ja_cadastrado_com_host_recusado_segue_no_catalogo(ctx):
    sid = _secret(ctx)
    _grant(ctx, sid, ctx["x"])
    with session_scope() as s:
        s.get(ExternalSecret, sid).base_url = "https://127.1/v1"
    assert [x["base_url"] for x in es.list_secrets()] == ["https://127.1/v1"]
    assert [x["base_url"] for x in es.list_system_secrets(ctx["x"].id)] == ["https://127.1/v1"]
    es.delete_secret(sid, actor=ctx["admin"])


@pytest.mark.parametrize("name", ["Authorization", "X-Api-Key", "api-key"])
def test_cabecalho_valido(name):
    assert es.validate_header_name(name) == name


@pytest.mark.parametrize("name", ["", "Com Espaço", "Host", "Content-Length", "Transfer-Encoding", "x\r\ny"])
def test_cabecalho_invalido(name):
    with pytest.raises(es.InvalidSecret):
        es.validate_header_name(name)


def test_valor_e_prefixo_numa_linha_so(ctx):
    for value in ("", "   ", "a\nb"):
        with pytest.raises(es.InvalidSecret):
            es.create_secret("X", "https://api.x.com", "Authorization", value, actor=ctx["admin"])
    with pytest.raises(es.InvalidSecret):
        es.create_secret("X", "https://api.x.com", "Authorization", VALOR, header_prefix="Bearer\r\n",
                         actor=ctx["admin"])


# --- 3.1 autorização -----------------------------------------------------------------------------

def test_autorizacao_nasce_inativa_e_duplicada_e_recusada(ctx):
    sid = _secret(ctx)
    gid = _grant(ctx, sid, ctx["x"], rpm=30)
    view = es.list_system_secrets(ctx["x"].id)
    assert view == [{"grant_id": gid, "name": "OpenAI", "description": "LLM", "base_url": "https://api.openai.com",
                     "max_rpm": 30, "active": False, "alias": "openai", "env": "EXTERNAL_API_OPENAI"}]
    with pytest.raises(es.GrantExists):
        _grant(ctx, sid, ctx["x"])


def test_mesmo_segredo_em_dois_sistemas_independentes(ctx):
    sid = _secret(ctx)
    _grant(ctx, sid, ctx["x"], rpm=10)
    _grant(ctx, sid, ctx["y"], rpm=20)
    assert es.list_system_secrets(ctx["x"].id)[0]["max_rpm"] == 10
    assert es.list_system_secrets(ctx["y"].id)[0]["max_rpm"] == 20


@pytest.mark.parametrize("rpm", [0, -1, 10_000, "abc"])
def test_limite_fora_da_faixa(ctx, rpm):
    sid = _secret(ctx)
    with pytest.raises(es.InvalidLimit):
        es.grant_secret(sid, ctx["x"].id, rpm, "openai", actor=ctx["admin"])


def test_so_admin_autoriza(ctx):
    sid = _secret(ctx)
    with pytest.raises(NotPermitted):
        es.grant_secret(sid, ctx["x"].id, 10, "openai", actor=ctx["owner"])


# --- 3.2 ativação --------------------------------------------------------------------------------

def test_dono_ativa_e_app_recebe_so_o_endereco_local(ctx):
    sid = _secret(ctx)
    gid = _grant(ctx, sid, ctx["x"])
    result = es.activate(ctx["x"], gid, actor=ctx["owner"])
    assert result == {"alias": "openai", "env": "EXTERNAL_API_OPENAI"}
    assert es.app_env(ctx["x"].id) == {"EXTERNAL_API_OPENAI": "http://127.0.0.1:15600/openai"}
    assert VALOR not in json.dumps(es.app_env(ctx["x"].id))
    assert ctx["refreshes"]["systems"] == [[ctx["x"].id]]


def test_alias_que_gera_a_mesma_variavel_e_recusado_mesmo_desligada(ctx):
    a, b = _secret(ctx, "A"), _secret(ctx, "B")
    _grant(ctx, a, ctx["x"], alias="minha-api")
    with pytest.raises(es.AliasTaken):
        _grant(ctx, b, ctx["x"], alias="minha_api")
    gb = _grant(ctx, b, ctx["x"], alias="outra")
    with pytest.raises(es.AliasTaken):
        es.set_alias(gb, "MINHA-API", actor=ctx["admin"])


@pytest.mark.parametrize("alias", ["", "com espaço", "-comeca-com-hifen", "x" * 121])
def test_alias_invalido(ctx, alias):
    with pytest.raises(es.InvalidAlias):
        _grant(ctx, _secret(ctx), ctx["x"], alias=alias)


def test_alias_muda_so_por_admin_e_com_a_api_desligada(ctx):
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    with pytest.raises(NotPermitted):
        es.set_alias(gid, "llm", actor=ctx["owner"])
    assert es.set_alias(gid, "llm", actor=ctx["admin"]) == "llm"
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    with pytest.raises(es.InvalidAlias):
        es.set_alias(gid, "outro", actor=ctx["admin"])
    assert es.list_system_secrets(ctx["x"].id)[0]["alias"] == "llm"


def test_desligar_e_ligar_entrega_a_mesma_variavel(ctx):
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    before = es.app_env(ctx["x"].id)
    es.deactivate(ctx["x"], gid, actor=ctx["owner"])
    assert es.app_env(ctx["x"].id) == {}
    view = es.list_system_secrets(ctx["x"].id)[0]
    assert view["active"] is False and view["alias"] == "openai"
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    assert es.app_env(ctx["x"].id) == before


def test_alias_repetido_herdado_e_apontado_e_nao_liga_duas_vezes(ctx):
    ga, gb = _grant(ctx, _secret(ctx, "A"), ctx["x"]), _grant(ctx, _secret(ctx, "B"), ctx["x"])
    with session_scope() as s:
        row = s.get(ExternalSecretGrant, gb)
        row.alias, row.alias_key = "a", "A"
    assert all(sec["grants"][0]["repeated_alias"] for sec in es.list_secrets(ctx["admin"]))
    es.activate(ctx["x"], ga, actor=ctx["owner"])
    with pytest.raises(es.AliasTaken, match="administrador"):
        es.activate(ctx["x"], gb, actor=ctx["owner"])


def test_sem_autor_nada_muda(ctx):
    sid = _secret(ctx)
    with pytest.raises(NotPermitted):
        es.grant_secret(sid, ctx["x"].id, 10, "openai")
    gid = _grant(ctx, sid, ctx["x"])
    for action in (lambda: es.activate(ctx["x"], gid), lambda: es.set_limit(gid, 5),
                   lambda: es.set_alias(gid, "y"), lambda: es.revoke_grant(gid)):
        with pytest.raises(NotPermitted):
            action()


def test_usuario_so_de_grupo_nao_ativa(ctx):
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    with pytest.raises(NotPermitted):
        es.activate(ctx["x"], gid, actor=ctx["other"])


@pytest.mark.parametrize("mode", [ExecutionMode.reduced, ExecutionMode.legacy])
def test_sistema_sem_confinamento_de_rede_nao_ativa(ctx, mode):
    _set_mode(ctx["x"], mode)
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    with pytest.raises(es.NotIsolated):
        es.activate(ctx["x"], gid, actor=ctx["owner"])


def test_sistema_so_implantacao_ativa_mesmo_sem_sandboxed(ctx):
    with session_scope() as s:
        row = s.get(System, ctx["x"].id)
        row.kind, row.execution_mode = "deploy_only", ExecutionMode.reduced
    ctx["x"].kind, ctx["x"].execution_mode = "deploy_only", ExecutionMode.reduced
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    assert es.activate(ctx["x"], gid, actor=ctx["owner"])["env"] == "EXTERNAL_API_OPENAI"


def test_driver_sem_suporte_recusa(ctx, monkeypatch):
    class SemGateway:
        supports_api_gateway = False

    monkeypatch.setattr("appaiforge.drivers.get_driver", lambda: SemGateway())
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    with pytest.raises(es.GatewayUnsupported):
        es.activate(ctx["x"], gid, actor=ctx["owner"])


def test_os_dois_drivers_oferecem_o_gateway():
    from appaiforge.drivers.docker_driver import DockerProvisioningDriver
    from appaiforge.drivers.kubernetes_driver import KubernetesProvisioningDriver

    assert DockerProvisioningDriver.supports_api_gateway is True
    assert KubernetesProvisioningDriver.supports_api_gateway is True


# --- 3.3 revogação, limite e avisos --------------------------------------------------------------

def test_revogacao_reaplica_so_o_gateway_e_avisa(ctx):
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    es.revoke_grant(gid, actor=ctx["admin"])
    assert _routes(ctx["x"]) == []
    assert es.list_system_secrets(ctx["x"].id) == []
    assert ctx["refreshes"]["gateways"] == [[ctx["x"].id]]
    notice = es.list_notices(ctx["x"].id)[0]
    assert notice["kind"] == "revoked" and notice["secret_name"] == "OpenAI"
    es.dismiss_notice(ctx["x"], notice["id"], actor=ctx["owner"])
    assert es.list_notices(ctx["x"].id) == []


def test_revogar_inativa_nao_avisa(ctx):
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    es.revoke_grant(gid, actor=ctx["admin"])
    assert es.list_notices(ctx["x"].id) == [] and ctx["refreshes"]["gateways"] == []


def test_reducao_de_limite_vale_na_hora_e_avisa(ctx):
    gid = _grant(ctx, _secret(ctx), ctx["x"], rpm=60)
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    es.set_limit(gid, 10, actor=ctx["admin"])
    assert _routes(ctx["x"])[0]["max_rpm"] == 10
    assert ctx["refreshes"]["gateways"] == [[ctx["x"].id]]
    assert es.list_notices(ctx["x"].id)[0]["kind"] == "limit_lowered"
    es.set_limit(gid, 30, actor=ctx["admin"])  # aumento: reaplica, sem novo aviso
    assert len(es.list_notices(ctx["x"].id)) == 1


def test_outro_dono_nao_dispensa_aviso(ctx):
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    es.revoke_grant(gid, actor=ctx["admin"])
    nid = es.list_notices(ctx["x"].id)[0]["id"]
    with pytest.raises(NotPermitted):
        es.dismiss_notice(ctx["x"], nid, actor=ctx["other"])


# --- o que o provisionamento lê (gateway e agente) -------------------------------------------------

def test_contexto_do_agente_nao_traz_o_valor(ctx):
    gid = _grant(ctx, _secret(ctx), ctx["x"], alias="OpenAI")
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    context = es.agent_context(ctx["x"].id)
    assert context == [{"alias": "OpenAI", "env": "EXTERNAL_API_OPENAI", "base_url": "https://api.openai.com",
                        "description": "LLM"}]
    section = es.agents_md_section(ctx["x"].id)
    assert "EXTERNAL_API_OPENAI" in section and VALOR not in section
    assert es.agents_md_section(ctx["y"].id) == ""


def test_guidelines_materializadas_trazem_a_secao(ctx, tmp_path, monkeypatch):
    from appaiforge import guidelines

    gid = _grant(ctx, _secret(ctx), ctx["x"])
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    monkeypatch.setenv("APPAIFORGE_WORKSPACES_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        path = guidelines.materialize(ctx["x"])
    finally:
        get_settings.cache_clear()
    content = open(path).read()
    assert "## APIs externas deste sistema" in content and "EXTERNAL_API_OPENAI" in content
    assert VALOR not in content


# --- 5.1 / 5.2 provisionamento (Docker falso) ----------------------------------------------------

def _provision_with_fake_docker(system, tmp_path, monkeypatch) -> list[dict]:
    import docker

    class FakeContainer:
        id = "fake-id"

    calls: list[dict] = []

    class FakeContainers:
        def get(self, name):
            raise docker.errors.NotFound("not found")

        def run(self, **kwargs):
            calls.append(kwargs)
            return FakeContainer()

    class FakeNetworks:
        def get(self, name):
            raise docker.errors.NotFound("not found")

        def create(self, name, driver=None):
            pass

    class FakeClient:
        containers = FakeContainers()
        networks = FakeNetworks()

    monkeypatch.setattr("appaiforge.provisioning._docker", lambda: FakeClient())
    monkeypatch.setattr("appaiforge.provisioning.set_container", lambda *a: None)
    monkeypatch.setenv("APPAIFORGE_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    monkeypatch.setenv("APPAIFORGE_HOST_WORKSPACES_DIR", str(tmp_path / "host-workspaces"))
    monkeypatch.setenv("APPAIFORGE_CONFIGS_DIR", str(tmp_path / "configs"))
    monkeypatch.setenv("APPAIFORGE_HOST_CONFIG_DIR", str(tmp_path / "host-configs"))
    get_settings.cache_clear()
    try:
        from appaiforge.provisioning import provision_system

        provision_system(system)
    finally:
        get_settings.cache_clear()
    return calls


def test_sem_api_ativa_nao_sobe_gateway_nem_variavel(ctx, tmp_path, monkeypatch):
    from appaiforge.provisioning import apigateway_sidecar_name

    calls = _provision_with_fake_docker(ctx["x"], tmp_path, monkeypatch)
    assert not any(c.get("name") == apigateway_sidecar_name("seg-x") for c in calls)
    system_call = next(c for c in calls if c.get("name") == "appaiforge-sys-seg-x")
    assert not any(k.startswith("EXTERNAL_API_") for k in system_call["environment"])
    assert system_call["environment"]["NO_PROXY"] == ""  # sistemas sem API externa ficam como antes


def test_ambiente_e_rotulo_do_sidecar_sem_o_valor(ctx, tmp_path, monkeypatch):
    from appaiforge.provisioning import apigateway_sidecar_name

    gid = _grant(ctx, _secret(ctx), ctx["x"])
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    calls = _provision_with_fake_docker(ctx["x"], tmp_path, monkeypatch)

    system_call = next(c for c in calls if c.get("name") == "appaiforge-sys-seg-x")
    assert system_call["environment"]["EXTERNAL_API_OPENAI"] == "http://127.0.0.1:15600/openai"
    # a chamada ao gateway (loopback) não pode ir pelo proxy de saída
    assert system_call["environment"]["NO_PROXY"] == "127.0.0.1,localhost"
    assert VALOR not in json.dumps(system_call["environment"])

    gw = next(c for c in calls if c.get("name") == apigateway_sidecar_name("seg-x"))
    assert gw["command"] == ["python", "/opt/apigateway/sidecar.py"]
    assert gw["network_mode"] == "container:fake-id"
    assert gw["labels"]["appaiforge.role"] == "apigateway-sidecar"
    # o ambiente inteiro: nada de valor, rotas, estado da internet ou token global
    env = dict(gw["environment"])
    chave = env.pop("APPAIFORGE_API_GATEWAY_KEY")
    assert env == {
        "SYSTEM_ID": ctx["x"].id, "LISTEN_PORT": "15600", "GATEWAY_ALLOW_PRIVATE_DESTINATIONS": "false",
        "GATEWAY_EXTRA_CA_PEM": "", "APPAIFORGE_PORTAL_INTERNAL_URL": get_settings().portal_internal_url,
    }
    # a chave entregue é a vigente; no rótulo, só a impressão digital
    pedido = api_gateway_key.seal(chave, {"op": "config"})
    assert api_gateway_key.open_request(ctx["x"].id, pedido) == ({"op": "config"}, chave)
    assert gw["labels"]["appaiforge.apigw-key"] == api_gateway_key.fingerprint(chave)
    assert gw["labels"]["appaiforge.apigw-config"] == _resumo(env)
    assert chave not in json.dumps(gw["labels"]) and chave not in json.dumps(system_call, default=str)

    # a porta do gateway nunca entra nas portas liberadas ao agente (D3: "só a app")
    profile = json.load(open(tmp_path / "configs" / "seg-x" / "agent-profile.json"))
    assert es.API_GATEWAY_PORT not in profile["connect_tcp_ports"]
    assert VALOR not in json.dumps(profile)
    for path in (tmp_path / "configs" / "seg-x").iterdir():
        assert VALOR not in path.read_text(errors="ignore"), path.name


def test_toggle_de_internet_reaplica_o_gateway(ctx, monkeypatch):
    from appaiforge.services import network_policy

    monkeypatch.setattr(network_policy, "_refresh_sidecar_async", lambda sid: None)
    network_policy.set_internet_enabled(ctx["x"].id, False, ctx["admin"])
    assert ctx["refreshes"]["gateways"] == []  # sem API ativa, nada a fazer
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    network_policy.set_internet_enabled(ctx["x"].id, True, ctx["admin"])
    assert ctx["refreshes"]["gateways"] == [[ctx["x"].id]]


def test_ca_adicional_vai_para_o_gateway(ctx, tmp_path, monkeypatch):
    from appaiforge.provisioning import api_gateway_sidecar_env

    pem = ca_pem("corporativa")
    ca = tmp_path / "ca.pem"
    ca.write_text(pem)
    gid = _grant(ctx, _secret(ctx), ctx["x"])
    es.activate(ctx["x"], gid, actor=ctx["owner"])
    monkeypatch.setenv("APPAIFORGE_API_GATEWAY_EXTRA_CA_FILE", str(ca))
    get_settings.cache_clear()
    try:
        env = api_gateway_sidecar_env(ctx["x"], "chave")
    finally:
        get_settings.cache_clear()
    assert env["GATEWAY_EXTRA_CA_PEM"] == pem  # arquivo já limpo: conteúdo idêntico, resumo idêntico


# --- troca do sidecar pela chave (Docker falso com estado) -------------------------------------

SISTEMA, SIDECAR = "appaiforge-sys-seg-x", "appaiforge-sys-seg-x-apigw"


class _Container:
    def __init__(self, host, name, labels, environment=None, status="running", network_mode=None, **_):
        self.host, self.name, self.labels, self.status = host, name, labels, status
        self.environment = environment or {}
        self.attrs = {"HostConfig": {"NetworkMode": network_mode},
                      "Config": {"Env": [f"{k}={v}" for k, v in self.environment.items()]}}
        self.id = f"id-{len(host.events)}-{name}"

    def remove(self, force=False):
        import docker

        if self.host.fail == "remove":
            raise docker.errors.APIError("remoção em andamento")
        self.host.events.append(("remove", self.name))
        del self.host.by_name[self.name]

    def start(self):
        self.host.events.append(("start", self.name))
        self.status = "running"

    def restart(self):
        self.host.events.append(("restart", self.name))


class _Images:
    """`missing`: imagens que não estão no host; `offline`: nem podem ser baixadas."""

    def __init__(self, host):
        self.host, self.missing, self.offline, self.tries = host, set(), False, 0

    def get(self, name):
        import docker

        if name in self.missing:
            raise docker.errors.ImageNotFound(name)

    def pull(self, name):
        import docker

        self.tries += 1
        if self.offline:
            raise docker.errors.APIError("registro fora do ar")
        self.host.events.append(("pull", name))
        self.missing.discard(name)


class _DockerHost:
    """Cliente falso: guarda os containers pelo nome e anota o que foi feito com eles."""

    def __init__(self):
        self.by_name, self.events, self.fail = {}, [], None
        self.containers = self
        self.images = _Images(self)

    def put(self, name, system_id, **labels):
        base = {"appaiforge.managed": "true", "appaiforge.system_id": system_id}
        self.by_name[name] = _Container(self, name, {**base, **labels})
        return self.by_name[name]

    def get(self, name):
        import docker

        if name not in self.by_name:
            raise docker.errors.NotFound(name)
        return self.by_name[name]

    def run(self, **kwargs):
        import docker

        name = kwargs["name"]
        self.events.append(("run", name))
        if self.fail == "create":
            raise docker.errors.APIError("imagem ausente")
        created = self.by_name[name] = _Container(self, **kwargs)
        if self.fail == "start":  # o Docker criou o container, mas não conseguiu iniciá-lo
            created.status = "created"
            raise docker.errors.APIError("falha ao iniciar")
        return created


@pytest.fixture()
def host(ctx, monkeypatch):
    """Sistema X ativo com uma API ligada; container do sistema e proxy no ar, sem gateway."""
    host = _DockerHost()
    monkeypatch.setattr("appaiforge.drivers.docker_driver._failed_pulls", {}, raising=False)
    monkeypatch.setattr("appaiforge.provisioning._docker", lambda: host)
    host.grant_id = _grant(ctx, _secret(ctx), ctx["x"])
    es.activate(ctx["x"], host.grant_id, actor=ctx["owner"])
    host.put(SISTEMA, ctx["x"].id)
    host.put(SISTEMA + "-httpsproxy", ctx["x"].id)
    with session_scope() as s:
        s.get(System, ctx["x"].id).container_id = host.by_name[SISTEMA].id
    return host


def _reconcile(ctx):
    from appaiforge.drivers.docker_driver import DockerProvisioningDriver

    DockerProvisioningDriver().reconcile_one(ctx["x"].id, "seg-x")


def _vigente(ctx, sidecar) -> bool:
    """O portal aceita a chave que está no ambiente do sidecar, e o rótulo é o dela."""
    chave = sidecar.environment["APPAIFORGE_API_GATEWAY_KEY"]
    aberto = api_gateway_key.open_request(ctx["x"].id, api_gateway_key.seal(chave, {}))
    return aberto is not None and sidecar.labels["appaiforge.apigw-key"] == api_gateway_key.fingerprint(chave)


def _rede(sidecar) -> str:
    return sidecar.attrs["HostConfig"]["NetworkMode"]


def _versao(ctx) -> int:
    with session_scope() as s:
        return s.get(System, ctx["x"].id).api_gateway_key_version


def _wait_refresh() -> None:
    for t in threading.enumerate():
        if t.name.startswith("refresh-apigw-"):
            t.join(10)


def test_reconciliacao_troca_o_sidecar_sem_rotulo(ctx, host):
    host.put(SIDECAR, ctx["x"].id)  # modelo antigo: rodando, sem o rótulo da chave
    _reconcile(ctx)
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)]  # o container do sistema fica intocado
    assert _vigente(ctx, host.by_name[SIDECAR])


def test_reconciliacao_mantem_o_vigente(ctx, host):
    _reconcile(ctx)  # ausente: cria
    sidecar, versao = host.by_name[SIDECAR], _versao(ctx)
    host.events.clear()
    _reconcile(ctx)
    assert host.events == [] and host.by_name[SIDECAR] is sidecar and _versao(ctx) == versao
    sidecar.status = "exited"  # vigente e parado: religa o mesmo, sem girar a chave
    _reconcile(ctx)
    assert host.events == [("start", SIDECAR)] and _versao(ctx) == versao


def test_reconciliacao_aceita_chave_mestra_anterior_do_chaveiro(ctx, host, keys):
    atual = get_settings().secret_key
    _reconcile(ctx)
    host.events.clear()
    keys("chave-mestra-nova", previous=atual)
    _reconcile(ctx)
    assert host.events == [] and _vigente(ctx, host.by_name[SIDECAR])


def test_reconciliacao_troca_quando_a_chave_mestra_anterior_sai(ctx, host, keys):
    _reconcile(ctx)
    host.events.clear()
    keys("chave-mestra-nova", accept_legacy=False)
    _reconcile(ctx)
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)]
    assert _vigente(ctx, host.by_name[SIDECAR])


def test_reconciliacao_nao_toca_sidecar_de_outro_dono(ctx, host):
    host.put(SIDECAR, "outro-sistema")
    _reconcile(ctx)
    assert host.events == [] and _versao(ctx) == 0


def test_revogar_troca_o_sidecar_antigo_e_nao_toca_o_vigente(ctx, host, monkeypatch):
    monkeypatch.setattr(es, "refresh_gateways", REFRESH_GATEWAYS)
    grants = [_grant(ctx, _secret(ctx, n), ctx["x"]) for n in ("B", "C")]
    for g in grants:
        es.activate(ctx["x"], g, actor=ctx["owner"])
    host.put(SIDECAR, ctx["x"].id)

    es.revoke_grant(grants[0], actor=ctx["admin"])
    _wait_refresh()
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)]
    sidecar = host.by_name[SIDECAR]
    assert _vigente(ctx, sidecar)

    host.events.clear()
    es.revoke_grant(grants[1], actor=ctx["admin"])
    _wait_refresh()
    assert host.events == [] and host.by_name[SIDECAR] is sidecar and _vigente(ctx, sidecar)

    es.revoke_grant(host.grant_id, actor=ctx["admin"])  # a última: o gateway sai
    _wait_refresh()
    assert host.events == [("remove", SIDECAR)] and SISTEMA in host.by_name


@pytest.mark.parametrize("fail", ["create", "start"])
def test_reconciliacao_conserta_criacao_que_falhou_depois_do_giro(ctx, host, caplog, fail):
    import docker

    host.put(SIDECAR, ctx["x"].id)
    host.fail = fail
    with pytest.raises(docker.errors.APIError) as erro:
        _reconcile(ctx)
    assert _versao(ctx) == 1  # a chave já girou
    host.fail = None
    _reconcile(ctx)
    sidecar = host.by_name[SIDECAR]
    assert sidecar.status == "running" and _vigente(ctx, sidecar)
    chave = sidecar.environment["APPAIFORGE_API_GATEWAY_KEY"]
    assert chave not in caplog.text and chave not in str(erro.value)


@pytest.mark.parametrize("via", ["reconciliacao", "refresh"])
def test_sidecar_preso_a_rede_de_um_container_que_saiu_e_trocado(ctx, host, via):
    _reconcile(ctx)
    novo = host.put(SISTEMA, ctx["x"].id)  # o container do sistema foi trocado por fora
    host.events.clear()
    if via == "refresh":
        REFRESH_GATEWAYS([ctx["x"].id])
        _wait_refresh()
    else:
        _reconcile(ctx)
    sidecar = host.by_name[SIDECAR]
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)]
    assert _rede(sidecar) == f"container:{novo.id}" and _vigente(ctx, sidecar)


def test_mudar_o_segredo_ou_a_internet_nao_muda_o_resumo_nem_troca_o_sidecar(ctx, host):
    _reconcile(ctx)
    sidecar = host.by_name[SIDECAR]
    revisao = gateway_delivery.config_for(ctx["x"].id)["revision"]
    host.events.clear()
    with session_scope() as s:
        sid = s.execute(select(ExternalSecret.id)).scalar_one()

    def editar(**kw):
        campos = {"name": "OpenAI", "base_url": "https://api.openai.com", "header_name": "Authorization",
                  "header_prefix": "Bearer ", **kw}
        es.update_secret(sid, **campos, actor=ctx["admin"])

    def internet():
        with session_scope() as s:
            s.get(System, ctx["x"].id).internet_enabled = False

    for mudar in (lambda: editar(value="valor-trocado-789"), lambda: es.set_limit(host.grant_id, 7, actor=ctx["admin"]),
                  lambda: editar(base_url="https://api.outra.com"), internet):
        mudar()
        nova = gateway_delivery.config_for(ctx["x"].id)["revision"]
        assert nova != revisao  # a mudança chega ao gateway pela configuração...
        revisao = nova
        _reconcile(ctx)
        REFRESH_GATEWAYS([ctx["x"].id])
        _wait_refresh()
        assert host.events == [] and host.by_name[SIDECAR] is sidecar  # ...sem trocar o sidecar


@pytest.mark.parametrize("variavel", ["PORTAL_INTERNAL_URL", "API_GATEWAY_EXTRA_CA_FILE",
                                      "API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS"])
def test_mudar_a_configuracao_do_portal_troca_o_sidecar(ctx, host, monkeypatch, tmp_path, variavel):
    ca = tmp_path / "ca.pem"
    ca.write_text(ca_pem("corporativa"))
    valor = {"PORTAL_INTERNAL_URL": "http://portal-novo:8080", "API_GATEWAY_EXTRA_CA_FILE": str(ca),
             "API_GATEWAY_ALLOW_PRIVATE_DESTINATIONS": "true"}[variavel]
    _reconcile(ctx)
    antes = host.by_name[SIDECAR].labels["appaiforge.apigw-config"]
    host.events.clear()
    monkeypatch.setenv(f"APPAIFORGE_{variavel}", valor)
    get_settings.cache_clear()
    _reconcile(ctx)
    sidecar = host.by_name[SIDECAR]
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)] and _vigente(ctx, sidecar)
    assert sidecar.labels["appaiforge.apigw-config"] == _resumo(sidecar.environment) != antes
    host.events.clear()
    _reconcile(ctx)
    assert host.events == []


def test_sidecar_sem_o_resumo_da_configuracao_e_trocado(ctx, host):
    _reconcile(ctx)
    del host.by_name[SIDECAR].labels["appaiforge.apigw-config"]
    host.events.clear()
    _reconcile(ctx)
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)]


def test_refresh_ignora_sistema_arquivado(ctx, host, caplog):
    del host.by_name[SISTEMA]
    with session_scope() as s:
        s.get(System, ctx["x"].id).status = SystemStatus.archived
    REFRESH_GATEWAYS([ctx["x"].id])
    _wait_refresh()
    assert host.events == [] and "não foi possível reaplicar" not in caplog.text


def _passada(ctx, monkeypatch, status=SystemStatus.active) -> list[str]:
    """Uma passada da reconciliação com o sistema X nesse estado; devolve as rotas republicadas."""
    from appaiforge import provisioning
    from appaiforge.drivers.docker_driver import DockerProvisioningDriver

    publicadas: list[str] = []
    monkeypatch.setattr(provisioning, "publish_app_by_slug", publicadas.append)
    with session_scope() as s:
        s.get(System, ctx["x"].id).status = status
    monkeypatch.setattr("appaiforge.drivers.get_driver", DockerProvisioningDriver)
    monkeypatch.setattr(provisioning, "_check_connections_health", lambda: None)
    provisioning.reconcile()
    return publicadas


def _configurar(monkeypatch, **variaveis) -> None:
    for nome, valor in variaveis.items():
        monkeypatch.setenv(f"APPAIFORGE_{nome}", str(valor))
    get_settings.cache_clear()


def _estragar(ca, como: str) -> None:
    pem = ca_pem("outra")
    if como == "ausente":
        ca.unlink()
    else:
        ca.write_bytes({
            "latin-1": b"certificado \xe7",
            "sem certificado": b"ainda vou colar aqui\n",
            "base64 ruim": b"-----BEGIN CERTIFICATE-----\nteste\n-----END CERTIFICATE-----\n",
            "acento dentro": pem.replace("\n", "\né", 1).encode(),
            "um bom e um ruim": (pem + "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n").encode(),
            "cortado": (pem + pem[:200]).encode(),
            "grande": (pem * (120_000 // len(pem) + 1)).encode(),
        }[como])


CA_RUIM = ["ausente", "latin-1", "sem certificado", "base64 ruim", "acento dentro", "um bom e um ruim", "cortado",
           "grande"]


def _gateway_com_ca(monkeypatch, host, ctx, pem: str) -> None:
    """Um gateway em execução criado por um portal que não validava a CA."""
    from appaiforge import provisioning

    with monkeypatch.context() as m:
        m.setattr(provisioning, "_gateway_extra_ca", lambda current: pem)
        _reconcile(ctx)
    assert host.by_name[SIDECAR].environment["GATEWAY_EXTRA_CA_PEM"] == pem
    host.events.clear()


def test_ca_leva_so_os_certificados_e_nao_troca_o_sidecar_em_laco(ctx, host, monkeypatch, tmp_path, caplog):
    um, dois = ca_pem("corporativa"), ca_pem("outra")
    ca = tmp_path / "ca.pem"
    ca.write_text(f"# Autoridade da organização\n{um}\n# emissão\n{dois}-----BEGIN PRIVATE KEY-----\nsegredo\n")
    _configurar(monkeypatch, API_GATEWAY_EXTRA_CA_FILE=ca)
    _reconcile(ctx)
    assert host.by_name[SIDECAR].environment["GATEWAY_EXTRA_CA_PEM"] == um + dois
    host.events.clear()
    _reconcile(ctx)
    assert host.events == [] and str(ca) not in caplog.text


def test_ca_em_formas_que_o_gateway_ja_aceitava(ctx, monkeypatch, tmp_path, caplog):
    from appaiforge.provisioning import api_gateway_sidecar_config

    um = ca_pem("corporativa")
    x509 = ca_pem("outra").replace(" CERTIFICATE", " X509 CERTIFICATE")
    citado = "# cole o bloco -----BEGIN CERTIFICATE----- abaixo\n"
    ca = tmp_path / "ca.pem"
    _configurar(monkeypatch, API_GATEWAY_EXTRA_CA_FILE=ca)
    for conteudo, esperado in [(x509, x509), (um + x509, um + x509), (citado + um, um),
                               ("-----END CERTIFICATE-----\n" + um, um), (um.replace("\n", "\r\n"), um)]:
        ca.write_bytes(conteudo.encode())
        assert api_gateway_sidecar_config(ctx["x"].id)["GATEWAY_EXTRA_CA_PEM"] == esperado
    assert caplog.text == ""


def test_ca_com_comentarios_de_um_gateway_anterior_e_trocada_uma_vez(ctx, host, monkeypatch, tmp_path):
    texto = "# CA\n" + ca_pem("corporativa")
    ca = tmp_path / "ca.pem"
    ca.write_text(texto)
    _configurar(monkeypatch, API_GATEWAY_EXTRA_CA_FILE=ca)
    _gateway_com_ca(monkeypatch, host, ctx, texto)
    _reconcile(ctx)
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)]
    host.events.clear()
    _reconcile(ctx)
    assert host.events == []


@pytest.mark.parametrize("como", CA_RUIM)
def test_ca_ruim_mantem_a_do_gateway_em_execucao_como_ela_esta(ctx, host, monkeypatch, tmp_path, como):
    """A CA em uso vale como foi entregue, com comentário e tudo: limpá-la pareceria uma mudança."""
    ca = tmp_path / "ca.pem"
    ca.write_text("")
    _configurar(monkeypatch, API_GATEWAY_EXTRA_CA_FILE=ca)
    _gateway_com_ca(monkeypatch, host, ctx, "# CA\n" + ca_pem("corporativa"))
    _estragar(ca, como)
    _reconcile(ctx)
    assert host.events == []


@pytest.mark.parametrize("atual", ["texto qualquer", "# organização\n"])
def test_gateway_em_laco_com_ca_ruim_e_trocado_por_um_sem_ela(ctx, host, monkeypatch, tmp_path, atual):
    ca = tmp_path / "ca.pem"
    ca.write_text(atual)
    _configurar(monkeypatch, API_GATEWAY_EXTRA_CA_FILE=ca)
    _gateway_com_ca(monkeypatch, host, ctx, atual)
    _reconcile(ctx)
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)]
    assert host.by_name[SIDECAR].environment["GATEWAY_EXTRA_CA_PEM"] == ""
    host.events.clear()
    _reconcile(ctx)
    assert host.events == []


def test_ca_grande_demais_tem_aviso_proprio_e_o_limite_conta_so_os_certificados(ctx, monkeypatch, tmp_path, caplog):
    from appaiforge.provisioning import api_gateway_sidecar_config

    pem = ca_pem("corporativa")
    cabe = pem * (120_000 // len(pem))
    ca = tmp_path / "ca.pem"
    ca.write_text("# comentário\n" * 20_000 + cabe)
    _configurar(monkeypatch, API_GATEWAY_EXTRA_CA_FILE=ca)
    assert api_gateway_sidecar_config(ctx["x"].id)["GATEWAY_EXTRA_CA_PEM"] == cabe and caplog.text == ""
    ca.write_text(cabe + pem)
    assert api_gateway_sidecar_config(ctx["x"].id)["GATEWAY_EXTRA_CA_PEM"] == ""
    assert "120000 bytes" in caplog.text


@pytest.mark.parametrize("como", CA_RUIM)
def test_ca_ilegivel_nao_troca_o_sidecar_nem_aborta_a_passada(ctx, host, monkeypatch, tmp_path, caplog, como):
    ca = tmp_path / "ca.pem"
    ca.write_text(ca_pem("corporativa"))
    _configurar(monkeypatch, API_GATEWAY_EXTRA_CA_FILE=ca)
    _reconcile(ctx)
    sidecar = host.by_name[SIDECAR]
    host.events.clear()
    _estragar(ca, como)
    for _ in range(3):
        assert _passada(ctx, monkeypatch) == ["seg-x"]
    assert host.events == [] and host.by_name[SIDECAR] is sidecar
    assert caplog.text.count(str(ca)) == 1  # um aviso, não um por passada

    ca.write_text(ca_pem("corporativa"))  # voltou igual: nada a trocar
    _passada(ctx, monkeypatch)
    assert host.events == []
    _estragar(ca, como)  # outro episódio: avisa de novo, e o resto da configuração segue conferido
    _passada(ctx, monkeypatch)
    assert caplog.text.count(str(ca)) == 2
    _configurar(monkeypatch, PORTAL_INTERNAL_URL="http://portal-novo:8080")
    _passada(ctx, monkeypatch)
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)]


@pytest.mark.parametrize("como", CA_RUIM)
def test_sidecar_criado_sem_a_ca_ilegivel_e_trocado_quando_ela_volta(ctx, host, monkeypatch, tmp_path, caplog, como):
    ca = tmp_path / "ca.pem"
    ca.write_text(ca_pem("corporativa"))
    _estragar(ca, como)
    _configurar(monkeypatch, API_GATEWAY_EXTRA_CA_FILE=ca)
    _reconcile(ctx)
    assert host.by_name[SIDECAR].environment["GATEWAY_EXTRA_CA_PEM"] == "" and str(ca) in caplog.text
    host.events.clear()
    _reconcile(ctx)
    assert host.events == []
    ca.write_text(ca_pem("corporativa"))
    _reconcile(ctx)
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)]
    assert host.by_name[SIDECAR].environment["GATEWAY_EXTRA_CA_PEM"] == ca_pem("corporativa")


def test_imagem_nova_e_baixada_antes_de_trocar_o_sidecar(ctx, host, monkeypatch):
    _reconcile(ctx)
    host.events.clear()
    host.images.missing = {"appaiforge/base:nova"}
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    _passada(ctx, monkeypatch)
    assert host.events == [("pull", "appaiforge/base:nova"), ("remove", SIDECAR), ("run", SIDECAR)]
    assert _vigente(ctx, host.by_name[SIDECAR])
    host.events.clear()
    _passada(ctx, monkeypatch)
    assert host.events == []


def test_passada_baixa_a_imagem_sem_segurar_a_trava_do_sistema(ctx, host, monkeypatch):
    from appaiforge.provisioning import system_operation_lock

    host.put(SIDECAR, ctx["x"].id)  # modelo antigo: uma revogação precisa removê-lo sem esperar o download
    host.images.missing = {"appaiforge/base:nova"}
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    livre: list[bool] = []
    baixar = host.images.pull

    def tentar_a_trava():
        trava = system_operation_lock(ctx["x"].id)
        livre.append(trava.acquire(blocking=False))
        if livre[-1]:
            trava.release()

    def pull(name):
        outra = threading.Thread(target=tentar_a_trava)  # a trava é reentrante: só outra thread a disputa
        outra.start()
        outra.join(5)
        baixar(name)

    monkeypatch.setattr(host.images, "pull", pull)
    _passada(ctx, monkeypatch)
    assert livre == [True]
    assert host.events == [("pull", "appaiforge/base:nova"), ("remove", SIDECAR), ("run", SIDECAR)]


def test_passada_tenta_baixar_a_imagem_uma_vez_para_todos_os_sistemas(ctx, host, monkeypatch):
    from appaiforge.drivers import docker_driver

    monkeypatch.setattr(docker_driver, "_PULL_RETRY_SECONDS", 0)
    es.activate(ctx["y"], _grant(ctx, _secret(ctx, "B"), ctx["y"]), actor=ctx["admin"])
    host.put("appaiforge-sys-seg-y", ctx["y"].id)
    host.put("appaiforge-sys-seg-y-httpsproxy", ctx["y"].id)
    with session_scope() as s:
        s.get(System, ctx["y"].id).status = SystemStatus.active
    host.images.missing, host.images.offline = {"appaiforge/base:nova"}, True
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    assert sorted(_passada(ctx, monkeypatch)) == ["seg-x", "seg-y"]
    assert host.images.tries == 1 and host.events == []


@pytest.mark.parametrize("caso", ["sem API ativa", "arquivado", "imagem no host"])
def test_passada_nao_baixa_a_imagem_a_toa(ctx, host, monkeypatch, caso):
    if caso == "sem API ativa":
        _sem_api_ativa()
    if caso != "imagem no host":
        host.images.missing = {"appaiforge/base:nova"}
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    _passada(ctx, monkeypatch, SystemStatus.archived if caso == "arquivado" else SystemStatus.active)
    assert host.images.tries == 0


def test_falha_inesperada_ao_procurar_a_imagem_nao_interrompe_a_passada(ctx, host, monkeypatch):
    def get(name):
        raise ConnectionError("Docker fora do ar")

    monkeypatch.setattr(host.images, "get", get)
    assert _passada(ctx, monkeypatch) == ["seg-x"] and host.events == []


@pytest.mark.parametrize(("modelo", "via"), [("antigo", "reconciliacao"), ("novo", "reconciliacao"),
                                             ("novo", "refresh")])
def test_sem_a_imagem_o_sidecar_em_execucao_fica_com_a_chave_valida(ctx, host, monkeypatch, caplog, via, modelo):
    if modelo == "novo":
        _reconcile(ctx)
    else:
        host.put(SIDECAR, ctx["x"].id)
    sidecar, versao = host.by_name[SIDECAR], _versao(ctx)
    host.events.clear()
    host.images.missing, host.images.offline = {"appaiforge/base:nova"}, True
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")

    def conferir():
        if via == "refresh":
            REFRESH_GATEWAYS([ctx["x"].id])
            _wait_refresh()
        else:
            assert _passada(ctx, monkeypatch) == ["seg-x"]

    conferir()
    assert host.events == [] and host.by_name[SIDECAR] is sidecar and _versao(ctx) == versao
    assert "appaiforge/base:nova" in caplog.text and "registro fora do ar" in caplog.text
    host.images.missing = set()  # a imagem apareceu no host
    conferir()
    assert host.events[-2:] == [("remove", SIDECAR), ("run", SIDECAR)] and _vigente(ctx, host.by_name[SIDECAR])


def test_revogar_sem_a_imagem_remove_o_sidecar_antigo_e_a_reconciliacao_cria_o_novo(ctx, host, monkeypatch, caplog):
    monkeypatch.setattr(es, "refresh_gateways", REFRESH_GATEWAYS)
    outra = _grant(ctx, _secret(ctx, "B"), ctx["x"])
    es.activate(ctx["x"], outra, actor=ctx["owner"])
    host.put(SIDECAR, ctx["x"].id)  # modelo antigo: atenderia a API revogada com o que tem no ambiente
    host.images.missing, host.images.offline = {"appaiforge/base:nova"}, True
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    es.revoke_grant(outra, actor=ctx["admin"])
    _wait_refresh()
    assert host.events == [("remove", SIDECAR)] and _versao(ctx) == 0
    assert any(r.levelname == "WARNING" and "seg-x" in r.getMessage() and "removido" in r.getMessage()
               for r in caplog.records)
    assert _passada(ctx, monkeypatch) == ["seg-x"] and SIDECAR not in host.by_name  # ainda sem a imagem
    host.images.missing = set()
    _passada(ctx, monkeypatch)
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)] and _vigente(ctx, host.by_name[SIDECAR])


def test_mudanca_pedida_remove_o_sidecar_antigo_antes_de_baixar_a_imagem(ctx, host, monkeypatch):
    host.put(SIDECAR, ctx["x"].id)  # modelo antigo: durante um download demorado, atenderia a API revogada
    host.images.missing = {"appaiforge/base:nova"}
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    REFRESH_GATEWAYS([ctx["x"].id])
    _wait_refresh()
    assert host.events == [("remove", SIDECAR), ("pull", "appaiforge/base:nova"), ("run", SIDECAR)]
    assert _vigente(ctx, host.by_name[SIDECAR])


def test_falha_ao_remover_o_sidecar_antigo_vai_para_o_log_e_a_troca_segue(ctx, host, monkeypatch, caplog):
    from appaiforge.drivers import docker_driver

    monkeypatch.setattr(docker_driver.time, "sleep", lambda s: None)
    antigo = host.put(SIDECAR, ctx["x"].id)
    host.images.missing, host.images.offline = {"appaiforge/base:nova"}, True
    host.fail = "remove"
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    REFRESH_GATEWAYS([ctx["x"].id])
    _wait_refresh()
    assert host.events == [] and host.by_name[SIDECAR] is antigo and _versao(ctx) == 0
    erros = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert len(erros) == 1 and "seg-x" in erros[0] and "não pôde ser removido" in erros[0]
    assert host.images.tries == 1  # a imagem é procurada mesmo assim: com ela, a troca tenta remover de novo
    assert "indisponível" in caplog.text and "não foi trocado" not in caplog.text

    host.fail, host.images.missing = None, set()
    REFRESH_GATEWAYS([ctx["x"].id])
    _wait_refresh()
    assert host.events == [("remove", SIDECAR), ("run", SIDECAR)] and _vigente(ctx, host.by_name[SIDECAR])


def test_refresh_sem_a_imagem_nao_toca_sidecar_antigo_de_outro_dono(ctx, host, monkeypatch):
    host.put(SIDECAR, "outro-sistema")
    host.images.missing, host.images.offline = {"appaiforge/base:nova"}, True
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    REFRESH_GATEWAYS([ctx["x"].id])
    _wait_refresh()
    assert host.events == []


def test_falha_ao_baixar_a_imagem_nao_e_repetida_a_cada_sistema(ctx, host, monkeypatch, caplog):
    from appaiforge.drivers import docker_driver

    agora = [1000.0]
    monkeypatch.setattr(docker_driver.time, "monotonic", lambda: agora[0])
    host.images.missing, host.images.offline = {"appaiforge/base:nova", "appaiforge/base:outra"}, True
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    for slug in ("seg-x", "seg-y", "seg-z"):
        assert docker_driver._gateway_image_ready(host, slug, pull=True) is False
        assert f"{slug} " in caplog.text  # cada sistema que ficou para trás aparece no log
    assert host.images.tries == 1
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:outra")  # outra referência: tenta
    assert docker_driver._gateway_image_ready(host, "seg-x", pull=True) is False and host.images.tries == 2
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    agora[0] += 300  # a passada seguinte
    host.images.offline = False
    assert docker_driver._gateway_image_ready(host, "seg-x", pull=True) is True and host.images.tries == 3


def test_sem_a_imagem_o_sidecar_parado_e_religado_so_se_a_rede_dele_existe(ctx, host, monkeypatch):
    _reconcile(ctx)
    host.by_name[SIDECAR].status = "exited"
    host.events.clear()
    host.images.missing, host.images.offline = {"appaiforge/base:nova"}, True
    _configurar(monkeypatch, BASE_IMAGE="appaiforge/base:nova")
    _reconcile(ctx)
    assert host.events == [("start", SIDECAR)]
    host.by_name[SIDECAR].status = "exited"
    host.put(SISTEMA, ctx["x"].id)
    host.events.clear()
    _reconcile(ctx)
    assert host.events == []


def _sem_api_ativa() -> None:
    with session_scope() as s:
        s.execute(select(ExternalSecretGrant)).scalar_one().active = False


@pytest.mark.parametrize("status", ["running", "exited"])
def test_reconciliacao_remove_o_sidecar_de_sistema_sem_api_ativa(ctx, host, status):
    host.put(SIDECAR, ctx["x"].id).status = status
    _sem_api_ativa()
    _reconcile(ctx)
    assert host.events == [("remove", SIDECAR)] and _versao(ctx) == 0
    host.events.clear()
    _reconcile(ctx)  # já sem sidecar: nada a fazer
    assert host.events == [] and SISTEMA in host.by_name


def test_sem_api_ativa_sidecar_de_outro_dono_fica(ctx, host):
    host.put(SIDECAR, "outro-sistema")
    _sem_api_ativa()
    _reconcile(ctx)
    assert host.events == [] and SIDECAR in host.by_name


def test_falha_ao_remover_o_sidecar_sem_api_ativa_so_avisa_e_e_repetida(ctx, host, caplog):
    host.put(SIDECAR, ctx["x"].id)
    _sem_api_ativa()
    host.fail = "remove"
    _reconcile(ctx)
    avisos = [r for r in caplog.records if "seg-x" in r.getMessage() and "remoção em andamento" in r.getMessage()]
    assert [r.levelname for r in avisos] == ["WARNING"] and SIDECAR in host.by_name
    host.fail = None
    _reconcile(ctx)
    assert host.events == [("remove", SIDECAR)]


def test_falha_ao_remover_o_sidecar_ao_revogar_a_ultima_api_vai_para_o_log(ctx, host, monkeypatch, caplog):
    from appaiforge.drivers import docker_driver

    monkeypatch.setattr(docker_driver.time, "sleep", lambda s: None)
    host.put(SIDECAR, ctx["x"].id)
    _sem_api_ativa()
    host.fail = "remove"
    REFRESH_GATEWAYS([ctx["x"].id])
    _wait_refresh()
    erros = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert len(erros) == 1 and "seg-x" in erros[0] and "não pôde ser removido" in erros[0]


def test_refresh_cria_o_sidecar_ausente(ctx, host):
    REFRESH_GATEWAYS([ctx["x"].id])
    _wait_refresh()
    assert host.events == [("run", SIDECAR)] and _vigente(ctx, host.by_name[SIDECAR])


def test_refresh_usa_o_container_do_sistema_que_existe_e_nao_o_id_gravado(ctx, host):
    with session_scope() as s:
        s.get(System, ctx["x"].id).container_id = "id-de-um-container-ja-removido"
    REFRESH_GATEWAYS([ctx["x"].id])
    _wait_refresh()
    assert _rede(host.by_name[SIDECAR]) == f"container:{host.by_name[SISTEMA].id}"


def test_falha_ao_girar_a_chave_mantem_o_sidecar_em_execucao(ctx, host, monkeypatch):
    host.put(SIDECAR, ctx["x"].id)

    def sem_banco(system_id):
        raise RuntimeError("banco fora do ar")

    monkeypatch.setattr(api_gateway_key, "rotate", sem_banco)
    with pytest.raises(RuntimeError):
        _reconcile(ctx)
    assert host.events == []


# --- 5.4 registro das chamadas -------------------------------------------------------------------

def test_registro_de_chamadas_saneia_e_corta(ctx):
    n = es.record_calls(ctx["x"].id, [
        {"alias": "openai", "secret_name": "OpenAI", "method": "post", "path": "/v1/chat?token=x",
         "status": 200, "outcome": "ok", "request_bytes": 10, "response_bytes": 20, "duration_ms": 30},
        {"alias": "openai", "method": "GET", "path": "/" + "a" * 500, "outcome": "inventado"},
        "lixo",
    ])
    assert n == 2
    calls = es.list_calls(ctx["x"].id)
    by_outcome = {c["outcome"]: c for c in calls}
    assert by_outcome["ok"]["path"] == "/v1/chat" and by_outcome["ok"]["method"] == "POST"
    assert by_outcome["bad_request"]["status"] is None and len(by_outcome["bad_request"]["path"]) == 300


def test_registro_invalido_nao_derruba_os_demais(ctx):
    def bom(path):
        return {"alias": "openai", "secret_name": "OpenAI", "method": "GET", "path": path, "status": 200,
                "outcome": "ok", "request_bytes": 10, "response_bytes": 20, "duration_ms": 30}

    ruins = {
        "/nul\x00a": {"alias": "o\x00pen", "secret_name": "Open\x00AI", "method": "GE\x00T"},
        "/solto\ud800b": {"alias": "o\udfffpen", "secret_name": "Open\ud800AI", "method": "GE\udc00T"},
        "/infinito": {"status": float("inf"), "request_bytes": float("inf"), "response_bytes": float("-inf"),
                      "duration_ms": float("nan")},
        "/enorme": {"status": 10**30, "request_bytes": 10**30, "response_bytes": 2**31, "duration_ms": -(10**30)},
        "/negativo": {"status": -1, "request_bytes": -1},
        "/booleano": {"status": True, "request_bytes": True, "response_bytes": True, "duration_ms": True},
        "/lista": {"outcome": ["ok"]},
        "/objeto": {"outcome": {"ok": 1}},
        "/cresce": {"method": "\u00df" * 10},  # maiúsculas de "ß" ocupam o dobro
    }
    lote = [bom("/antes")]
    for path, campos in ruins.items():
        lote += [{**bom(path), **campos}, "lixo", bom(path + "/vizinho")]
    assert es.record_calls(ctx["x"].id, lote) == 1 + 2 * len(ruins)

    calls = {c["path"]: c for c in es.list_calls(ctx["x"].id)}
    assert len(calls) == 1 + 2 * len(ruins)
    for path in ["/antes", *(p.replace("\x00", "").replace("\ud800", "") + "/vizinho" for p in ruins)]:
        vizinho = {k: v for k, v in calls[path].items() if k not in ("path", "created_at")}
        assert vizinho == {k: v for k, v in bom(path).items() if k != "path"}, path

    for path in ("/nula", "/soltob"):
        assert (calls[path]["alias"], calls[path]["secret_name"], calls[path]["method"]) == (
            "open", "OpenAI", "GET")
    numeros = ("status", "request_bytes", "response_bytes", "duration_ms")
    top = 2**31 - 1
    assert [calls["/infinito"][k] for k in numeros] == [None, 0, 0, 0]
    assert [calls["/enorme"][k] for k in numeros] == [None, top, top, 0]
    assert [calls["/negativo"][k] for k in numeros] == [None, 0, 20, 30]
    assert [calls["/booleano"][k] for k in numeros] == [None, 0, 0, 0]
    assert calls["/lista"]["outcome"] == calls["/objeto"]["outcome"] == "bad_request"
    assert calls["/cresce"]["method"] == "S" * 10


def test_retencao_apaga_o_que_passou_do_prazo(ctx):
    es.record_calls(ctx["x"].id, [{"alias": "a", "method": "GET", "path": "/", "outcome": "ok"}])
    with session_scope() as s:
        row = s.execute(select(ExternalApiCall)).scalar_one()
        row.created_at = row.created_at - timedelta(days=40)
    es.record_calls(ctx["x"].id, [{"alias": "a", "method": "GET", "path": "/novo", "outcome": "ok"}])
    assert es.purge_old_calls(30) == 1
    assert [c["path"] for c in es.list_calls(ctx["x"].id)] == ["/novo"]


@pytest.fixture()
def client(ctx, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from appaiforge.api_gateway_routes import router

    monkeypatch.setenv("APPAIFORGE_API_GATEWAY_SERVICE_TOKEN", "token-de-teste")
    get_settings.cache_clear()
    app = FastAPI()
    app.include_router(router)
    yield TestClient(app)
    get_settings.cache_clear()


def test_rota_interna_exige_token(client, ctx):
    url = "/internal/api-gateway/calls"
    body = {"system_id": ctx["x"].id, "calls": [{"alias": "a", "method": "GET", "path": "/", "outcome": "ok"}]}
    assert client.post(url, json=body).status_code == 401
    assert client.post(url, json=body, headers={"x-aidb-apigw-token": "errado"}).status_code == 401
    # fora do ASCII também é recusa, não erro 500
    assert client.post(url, json=body, headers={"x-aidb-apigw-token": "é".encode()}).status_code == 401
    r = client.post(url, json=body, headers={"x-aidb-apigw-token": "token-de-teste"})
    assert r.status_code == 200 and r.json() == {"recorded": 1}
    assert client.post(url, content=b"nao-json", headers={"x-aidb-apigw-token": "token-de-teste"}).status_code == 400


# --- 5.3 reconciliação ---------------------------------------------------------------------------

def _reconcile_apigw(ctx, monkeypatch, *, active: bool, present: bool):
    import docker

    from appaiforge.drivers import docker_driver
    from appaiforge.provisioning import api_gateway_sidecar_env, apigateway_sidecar_name

    created, revived = [], []
    labels = {"appaiforge.managed": "true", "appaiforge.system_id": ctx["x"].id,
              "appaiforge.apigw-key": api_gateway_key.fingerprint(api_gateway_key.rotate(ctx["x"].id)),
              "appaiforge.apigw-config": _resumo(api_gateway_sidecar_env(ctx["x"], "chave"))}
    attrs = {"HostConfig": {"NetworkMode": "container:cid-1"}}

    class FakeContainers:
        def get(self, name):
            if present and name == apigateway_sidecar_name("seg-x"):
                return type("C", (), {"name": name, "labels": labels, "attrs": attrs, "status": "running"})()
            raise docker.errors.NotFound(name)

    class FakeClient:
        containers = FakeContainers()
        images = _Images(None)

    monkeypatch.setattr(docker_driver, "_docker", lambda: FakeClient())
    monkeypatch.setattr(docker_driver, "_revive_sidecar", lambda *a: revived.append(a[0].name))
    monkeypatch.setattr("appaiforge.services.external_secrets.has_active_apis", lambda sid: active)
    driver = docker_driver.DockerProvisioningDriver()
    monkeypatch.setattr(driver, "_provision_apigateway_sidecar", lambda system, cid: created.append((system.slug, cid)))
    driver._reconcile_apigateway_sidecar(ctx["x"].id, "seg-x", "cid-1")
    return created, revived


def test_reconciliacao_recria_gateway_ausente(ctx, monkeypatch):
    created, revived = _reconcile_apigw(ctx, monkeypatch, active=True, present=False)
    assert created == [("seg-x", "cid-1")] and revived == []


def test_reconciliacao_religa_gateway_presente_sem_recriar(ctx, monkeypatch):
    created, revived = _reconcile_apigw(ctx, monkeypatch, active=True, present=True)
    assert created == [] and revived == ["appaiforge-sys-seg-x-apigw"]


def test_reconciliacao_ignora_sistema_sem_api_ativa(ctx, monkeypatch):
    created, revived = _reconcile_apigw(ctx, monkeypatch, active=False, present=False)
    assert created == [] and revived == []
