"""Unitários da allow-list do proxy HTTP(S) de saída (change
agent-https-forward-proxy): resolução do host do provedor (task 3.1),
allow-list padrão por sistema (3.2/3.3), os dois controles por sistema
(4.1-4.3 — internet habilitada, modo restrito) e a integração com o
provisionamento sem Docker real (5.1/5.3)."""

import json

import pytest

from appaiforge import auth
from appaiforge.config import get_settings
from appaiforge.models import UserType
from appaiforge.provisioning import PACKAGE_REGISTRY_HOSTS, default_https_allowlist
from appaiforge.services import catalog, network_policy
from appaiforge.services.systems import create_system
from tests.conftest import admin_user


@pytest.fixture()
def admin(clean_db):
    catalog.ensure_presets()
    return auth.create_user("https-proxy@adm.local", "pw", UserType.admin.value)


@pytest.fixture()
def editor(clean_db):
    catalog.ensure_presets()
    return auth.create_user("https-proxy-ed@t.local", "pw", UserType.editor.value)


# ---------- 3.1: resolução do host do provedor ----------

def test_provider_host_openrouter():
    assert catalog.provider_host({"id": "openrouter", "base_url": None}) == "openrouter.ai"


def test_provider_host_openai():
    assert catalog.provider_host({"id": "openai", "base_url": None}) == "api.openai.com"


def test_provider_host_anthropic():
    assert catalog.provider_host({"id": "anthropic", "base_url": None}) == "api.anthropic.com"


def test_provider_host_glm_sem_base_url_cai_no_settings(monkeypatch):
    from appaiforge.config import get_settings

    monkeypatch.setenv("APPAIFORGE_GLM_BASE_URL", "https://api.z.ai/api/coding/paas/v4")
    get_settings.cache_clear()
    try:
        assert catalog.provider_host({"id": "glm", "base_url": None}) == "api.z.ai"
    finally:
        get_settings.cache_clear()


def test_provider_host_openai_compatible_usa_base_url():
    provider = {"id": "custom-1", "base_url": "https://meu-proxy.internal:8443/v1"}
    assert catalog.provider_host(provider) == "meu-proxy.internal"


# ---------- 3.2/3.3: allow-list padrão por sistema ----------

def test_allowlist_padrao_inclui_registros_de_pacote(editor):
    system = create_system(admin_user(), "Sys", "allowlist-pkg", provider="openrouter")
    allow = default_https_allowlist(system)
    for host_port in PACKAGE_REGISTRY_HOSTS:
        assert host_port in allow


def test_allowlist_padrao_sem_broker_inclui_host_do_provedor(editor, monkeypatch):
    monkeypatch.setenv("APPAIFORGE_INFERENCE_BROKER_ENABLED", "false")
    get_settings.cache_clear()
    try:
        system = create_system(admin_user(), "Sys", "allowlist-sem-broker", provider="openrouter")
        allow = default_https_allowlist(system)
        assert ("openrouter.ai", 443) in allow
    finally:
        get_settings.cache_clear()


def test_allowlist_padrao_com_broker_inclui_host_do_broker_nao_do_provedor(editor, monkeypatch):
    monkeypatch.setenv("APPAIFORGE_INFERENCE_BROKER_ENABLED", "true")
    get_settings.cache_clear()
    try:
        system = create_system(admin_user(), "Sys", "allowlist-com-broker", provider="openrouter")
        allow = default_https_allowlist(system)
        assert ("openrouter.ai", 443) not in allow
        extra = [hp for hp in allow if hp not in PACKAGE_REGISTRY_HOSTS]
        assert len(extra) == 1  # só o host:porta do broker, não o do provedor
    finally:
        get_settings.cache_clear()


# ---------- 4.1/4.2: pré-população da lista do modo restrito ----------

def test_sistema_novo_ja_nasce_com_a_lista_pre_populada(editor):
    system = create_system(admin_user(), "Sys", "preseed-create", provider="openrouter")
    domains = {d["domain"] for d in network_policy.list_allowed_domains(system.id)}
    assert domains == {h for h, _ in PACKAGE_REGISTRY_HOSTS}


def test_seed_e_idempotente_nao_duplica_nem_reseta_edicao_do_editor(editor):
    system = create_system(admin_user(), "Sys", "preseed-idempotente", provider="openrouter")
    network_policy.remove_allowed_domain(
        system.id, network_policy.list_allowed_domains(system.id)[0]["id"], admin_user(),
    )
    network_policy.add_allowed_domain(system.id, "minha-api.exemplo.com", admin_user())
    before = {d["domain"] for d in network_policy.list_allowed_domains(system.id)}

    network_policy.seed_default_domains_if_empty(system.id)  # chamar de novo não deve mexer

    after = {d["domain"] for d in network_policy.list_allowed_domains(system.id)}
    assert after == before
    assert "minha-api.exemplo.com" in after


def test_add_allowed_domain_e_idempotente(clean_db):
    from appaiforge import auth
    from appaiforge.models import UserType

    editor = auth.create_user("https-proxy-add@t.local", "pw", UserType.editor.value)
    system = create_system(admin_user(), "Sys", "add-idempotente", provider="openrouter")
    first = network_policy.add_allowed_domain(system.id, "exemplo.com", admin_user())
    second = network_policy.add_allowed_domain(system.id, "EXEMPLO.com", admin_user())  # mesmo domínio, outra caixa
    assert first is not None
    assert second is None
    assert [d["domain"] for d in network_policy.list_allowed_domains(system.id) if d["domain"] == "exemplo.com"]


# ---------- 4.3: allow-list final (internet habilitada x modo restrito) ----------

def test_allowlist_final_usa_a_padrao_por_default(editor):
    from appaiforge.services.systems import get_system

    system = create_system(admin_user(), "Sys", "final-default", provider="openrouter")
    allow = network_policy.final_https_allowlist(get_system(system.id))
    assert ("openrouter.ai", 443) in allow


def test_internet_desabilitada_esvazia_tudo_mesmo_com_modo_restrito_ligado(editor):
    from appaiforge.services.systems import get_system

    system = create_system(admin_user(), "Sys", "final-internet-off", provider="openrouter")
    network_policy.set_restricted_network(system.id, True, admin_user())
    network_policy.set_internet_enabled(system.id, False, admin_user())
    allow = network_policy.final_https_allowlist(get_system(system.id))
    assert allow == []


def test_modo_restrito_substitui_a_padrao_por_completo(editor):
    from appaiforge.services.systems import get_system

    system = create_system(admin_user(), "Sys", "final-restrito", provider="openrouter")
    network_policy.set_restricted_network(system.id, True, admin_user())
    allow = network_policy.final_https_allowlist(get_system(system.id))
    assert ("openrouter.ai", 443) not in allow  # provedor não entra, só a lista cadastrada
    assert set(allow) == {(h, 443) for h, _ in PACKAGE_REGISTRY_HOSTS}  # pré-populada


def test_broker_fica_na_lista_com_internet_desligada_e_no_modo_restrito(editor, monkeypatch):
    """O agente só alcança o broker pelo proxy: sem ele na lista, o sistema perderia o modelo."""
    from appaiforge.services.systems import get_system

    system = create_system(admin_user(), "Sys", "final-broker", provider="openrouter")
    monkeypatch.setattr(get_settings(), "inference_broker_enabled", True)
    monkeypatch.setattr(get_settings(), "inference_broker_url", "http://broker:4001")
    network_policy.set_restricted_network(system.id, True, admin_user())
    restrito = network_policy.final_https_allowlist(get_system(system.id))
    assert ("broker", 4001) in restrito and ("openrouter.ai", 443) not in restrito
    network_policy.set_internet_enabled(system.id, False, admin_user())
    assert network_policy.final_https_allowlist(get_system(system.id)) == [("broker", 4001)]


# ---------- 5.1/5.3: sidecar e env do container principal (sem Docker real) ----------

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


def test_provision_system_sobe_sidecar_do_proxy_https(editor, tmp_path, monkeypatch):
    from appaiforge.provisioning import httpsproxy_sidecar_name

    system = create_system(admin_user(), "Sys", "prov-httpsproxy", provider="openrouter")
    calls = _provision_with_fake_docker(system, tmp_path, monkeypatch)

    sidecar_call = next(c for c in calls if c.get("name") == httpsproxy_sidecar_name(system.slug))
    assert sidecar_call["command"] == ["python", "/opt/httpproxy/sidecar.py"]
    assert sidecar_call["network_mode"] == "container:fake-id"
    allow = json.loads(sidecar_call["environment"]["ALLOWED_HOSTS"])
    assert ["openrouter.ai", 443] in allow


def test_provision_system_injeta_http_proxy_env_no_container_principal(editor, tmp_path, monkeypatch):
    from appaiforge.provisioning import HTTPS_PROXY_PORT

    system = create_system(admin_user(), "Sys", "prov-http-proxy-env", provider="openrouter")
    calls = _provision_with_fake_docker(system, tmp_path, monkeypatch)

    main_call = next(c for c in calls if "volumes" in c)
    env = main_call["environment"]
    assert env["HTTP_PROXY"] == f"http://127.0.0.1:{HTTPS_PROXY_PORT}"
    assert env["HTTPS_PROXY"] == f"http://127.0.0.1:{HTTPS_PROXY_PORT}"


# ---------- sidecar de banco também para BigQuery (change agent-db-access-via-mcp-only, D7) ----------

def test_provision_system_sobe_sidecar_de_banco_so_com_bigquery(editor, tmp_path, monkeypatch, active_connection):
    from appaiforge.provisioning import dbgate_sidecar_name

    system = create_system(admin_user(), "Sys", "prov-dbgate-bq", provider="openrouter")
    active_connection(system, "dados", kind="bigquery", host="proj", port=0, database="ds",
                      username="sa@proj.iam.gserviceaccount.com", password="{}")
    calls = _provision_with_fake_docker(system, tmp_path, monkeypatch)

    sidecar_call = next(c for c in calls if c.get("name") == dbgate_sidecar_name(system.slug))
    manifest = json.loads(sidecar_call["environment"]["APPAIFORGE_DB_CONNECTIONS"])
    assert [(m["name"], m["kind"]) for m in manifest] == [("dados", "bigquery")]
    assert "mcp_port" in manifest[0] and "app_port" in manifest[0]


def test_chave_do_bigquery_so_no_sidecar_e_agente_so_com_o_mcp(editor, tmp_path, monkeypatch, active_connection):
    """change bigquery-credential-out-of-app, task 2.1: nada do env do container do sistema tem a
    chave; o perfil do agente libera só a porta do MCP, não a do gateway; o loopback fica fora do
    proxy de saída."""
    from appaiforge.provisioning import dbgate_sidecar_name

    system = create_system(admin_user(), "Sys", "prov-bq-chave", provider="openrouter")
    active_connection(system, "dados", kind="bigquery", host="proj", port=0, database="ds",
                      username="sa@proj.iam.gserviceaccount.com",
                      password='{"type": "service_account", "private_key": "-----BEGIN segredo-bq"}')
    calls = _provision_with_fake_docker(system, tmp_path, monkeypatch)

    sidecar_call = next(c for c in calls if c.get("name") == dbgate_sidecar_name(system.slug))
    (bq,) = json.loads(sidecar_call["environment"]["APPAIFORGE_DB_CONNECTIONS"])
    assert "credentials_base64" in bq["dsn"]
    main_call = next(c for c in calls if c.get("name") != dbgate_sidecar_name(system.slug)
                     and "HTTP_PROXY" in (c.get("environment") or {}))
    env = main_call["environment"]
    dump = json.dumps(env)
    assert "credentials_base64" not in dump and "segredo-bq" not in dump and "private_key" not in dump
    assert env["DATABASE_URL_DADOS"] == "bigquery://proj/ds?user_supplied_client=True"
    assert env["BIGQUERY_ENDPOINT_DADOS"] == f"http://127.0.0.1:{bq['app_port']}"
    assert "127.0.0.1" in env["NO_PROXY"]
    from appaiforge.provisioning import write_agent_profile

    profile = write_agent_profile(system, str(tmp_path / "perfil"), [bq])
    assert bq["mcp_port"] in profile["connect_tcp_ports"]
    assert bq["app_port"] not in profile["connect_tcp_ports"]


def test_sidecar_recebe_o_emulador_do_bigquery_so_quando_o_portal_tem(editor, tmp_path, monkeypatch, active_connection):
    from appaiforge.provisioning import dbgate_sidecar_name

    system = create_system(admin_user(), "Sys", "prov-bq-emu", provider="openrouter")
    active_connection(system, "dados", kind="bigquery", host="proj", port=0, database="ds",
                      username="sa@proj.iam.gserviceaccount.com", password="{}")
    monkeypatch.delenv("BIGQUERY_EMULATOR_HOST", raising=False)
    calls = _provision_with_fake_docker(system, tmp_path / "a", monkeypatch)
    sidecar = next(c for c in calls if c.get("name") == dbgate_sidecar_name(system.slug))
    assert "BIGQUERY_EMULATOR_HOST" not in sidecar["environment"]

    monkeypatch.setenv("BIGQUERY_EMULATOR_HOST", "http://emulador:9050")
    calls = _provision_with_fake_docker(system, tmp_path / "b", monkeypatch)
    sidecar = next(c for c in calls if c.get("name") == dbgate_sidecar_name(system.slug))
    assert sidecar["environment"]["BIGQUERY_EMULATOR_HOST"] == "http://emulador:9050"


def test_provision_system_sem_conexao_nao_sobe_sidecar_de_banco(editor, tmp_path, monkeypatch):
    from appaiforge.provisioning import dbgate_sidecar_name

    system = create_system(admin_user(), "Sys", "prov-dbgate-vazio", provider="openrouter")
    calls = _provision_with_fake_docker(system, tmp_path, monkeypatch)
    assert not [c for c in calls if c.get("name") == dbgate_sidecar_name(system.slug)]


def test_kubernetes_dbgate_container_leva_manifesto_com_bigquery(editor):
    from appaiforge.drivers.kubernetes_driver import _dbgate_container

    system = create_system(admin_user(), "Sys", "k8s-dbgate-bq", provider="openrouter")
    manifest = [{"name": "dados", "kind": "bigquery", "dsn": "bigquery://p/d", "mcp_port": 15450}]
    container = _dbgate_container(system, manifest, get_settings())
    env = {e.name: e.value for e in container.env}
    assert json.loads(env["APPAIFORGE_DB_CONNECTIONS"]) == manifest
    assert container.command == ["python", "/opt/dbproxy/sidecar.py"]


def test_kubernetes_chave_do_bigquery_so_no_container_dbgate(editor, active_connection):
    """change bigquery-credential-out-of-app, task 2.2: no pod, a chave vai só ao container
    `dbgate`; o container `agent` (agente e app) recebe a URL sem credencial e o gateway."""
    from appaiforge.agent_profiles import get_profile
    from appaiforge.drivers.kubernetes_driver import _agent_container, _dbgate_container
    from appaiforge.provisioning import _connection_env, db_connections_manifest

    system = create_system(admin_user(), "Sys", "k8s-bq-chave", provider="openrouter")
    active_connection(system, "dados", kind="bigquery", host="proj", port=0, database="ds",
                      username="sa@proj.iam.gserviceaccount.com", password='{"private_key": "segredo-bq"}')
    manifest = db_connections_manifest(system.id)
    settings = get_settings()
    agent = _agent_container(system, get_profile(system.agent_profile), _connection_env(system.id, manifest), settings)
    dbgate = _dbgate_container(system, manifest, settings)
    agent_env = {e.name: e.value for e in agent.env}
    dbgate_env = {e.name: e.value for e in dbgate.env}
    assert agent_env["DATABASE_URL_DADOS"] == "bigquery://proj/ds?user_supplied_client=True"
    assert "BIGQUERY_ENDPOINT_DADOS" in agent_env
    assert "credentials_base64" not in json.dumps(agent_env) and "segredo-bq" not in json.dumps(agent_env)
    assert "credentials_base64" in dbgate_env["APPAIFORGE_DB_CONNECTIONS"]


def test_com_conexao_de_banco_o_loopback_fica_fora_do_proxy_de_saida(editor, tmp_path, monkeypatch, active_connection):
    """O MCP de banco é HTTP em 127.0.0.1 (change agent-db-access-via-mcp-only): pelo proxy de
    saída a chamada voltava 403 e o agente ficava sem a ferramenta."""
    system = create_system(admin_user(), "Sys", "prov-noproxy-db", provider="openrouter")
    active_connection(system, "logistica")
    calls = _provision_with_fake_docker(system, tmp_path, monkeypatch)
    main_call = next(c for c in calls if "volumes" in c)
    assert main_call["environment"]["NO_PROXY"] == "127.0.0.1,localhost"


def test_provision_system_usa_o_estado_atual_do_sistema(clean_db, tmp_path, monkeypatch):
    """Internet desligada entre a leitura do sistema e o provisionamento: o proxy sobe sem destinos."""
    from appaiforge.db import session_scope
    from appaiforge.models import System
    from appaiforge.provisioning import httpsproxy_sidecar_name

    system = create_system(admin_user(), "Sys", "prov-velho", provider="openrouter")
    with session_scope() as s:
        s.get(System, system.id).internet_enabled = False
    assert system.internet_enabled is True
    calls = _provision_with_fake_docker(system, tmp_path, monkeypatch)
    sidecar = next(c for c in calls if c.get("name") == httpsproxy_sidecar_name(system.slug))
    assert json.loads(sidecar["environment"]["ALLOWED_HOSTS"]) == []


def test_provision_system_de_sistema_excluido_falha(clean_db):
    """Excluído enquanto o provisionamento esperava a trava: nada é criado para ele."""
    from types import SimpleNamespace

    from appaiforge.provisioning import provision_system

    with pytest.raises(ValueError, match="não encontrado"):
        provision_system(SimpleNamespace(id="excluido"))
