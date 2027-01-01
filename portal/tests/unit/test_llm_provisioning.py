"""Unitários da geração do opencode.json por tipo de provedor (tasks 3.1, 3.2)."""

import json
from unittest.mock import patch

import pytest


from appaiforge import auth
from appaiforge.models import ProviderKey, UserType
from appaiforge import inference_token
from appaiforge.agent_profiles import get_profile, resolve_credential_env
from appaiforge.config import get_settings
from appaiforge.provisioning import (
    _broker_base,
    _broker_credential_env,
    _provider_env,
    write_opencode_config,
)
from appaiforge.security import encrypt_secret
from appaiforge.services import catalog, connections
from appaiforge.services.systems import create_system
from tests.conftest import admin_user

GLM_BASE = "https://api.z.ai/api/coding/paas/v4"


@pytest.fixture()
def editor(clean_db):
    catalog.ensure_presets()
    return auth.create_user("prov@t.local", "pw", UserType.editor.value)


def _config(tmp_path, system):
    from appaiforge.provisioning import db_connections_manifest

    write_opencode_config(system, str(tmp_path), db_connections_manifest(system.id))
    with open(tmp_path / "opencode.json") as f:
        return json.load(f)


def test_glm_preset_mantem_comportamento(editor, tmp_path):
    system = create_system(editor, "G", "prov-glm")
    config = _config(tmp_path, system)
    assert config["model"] == "zhipuai/glm-4.6"
    assert config["provider"] == {"zhipuai": {"options": {"baseURL": GLM_BASE}, "models": {"glm-4.6": {}}}}


def test_openrouter_preset_declara_so_o_modelo(editor, tmp_path):
    system = create_system(admin_user(), "OR", "prov-or", provider="openrouter", model="openai/gpt-4o")
    config = _config(tmp_path, system)
    assert config["model"] == "openrouter/openai/gpt-4o"
    assert config["provider"] == {"openrouter": {"models": {"openai/gpt-4o": {}}}}


def test_modelo_fora_do_catalogo_do_opencode_fica_declarado(editor, tmp_path):
    """O catálogo embutido do opencode não conhece modelos novos da lista ao vivo do provedor (e não
    se atualiza atrás do proxy de saída): sem a declaração o agente recusava com "Model not found"."""
    system = create_system(admin_user(), "OR", "prov-or-novo", provider="openrouter", model="z-ai/glm-5.3-flashx-legal")
    config = _config(tmp_path, system)
    assert config["model"] == "openrouter/z-ai/glm-5.3-flashx-legal"
    assert "z-ai/glm-5.3-flashx-legal" in config["provider"]["openrouter"]["models"]


def test_provedor_openai_compatible(editor, tmp_path):
    catalog.create_provider("minha-ia", "Minha IA", "openai-compatible", "https://api.minha.ai/v1",
                            models=["m1", "m2"], actor=None)
    system = create_system(admin_user(), "M", "prov-mia", provider="minha-ia", model="m2")
    config = _config(tmp_path, system)
    assert config["model"] == "minha-ia/m2"
    block = config["provider"]["minha-ia"]
    assert block["npm"] == "@ai-sdk/openai-compatible"
    assert block["options"]["baseURL"] == "https://api.minha.ai/v1"
    assert set(block["models"]) == {"m1", "m2"}
    # sem declarar a variável, o opencode chamava o provedor sem credencial
    assert block["env"] == list(_credencial(system))


def _credencial(system) -> dict:
    from appaiforge.provisioning import _broker_credential_env

    return _broker_credential_env(system)


def test_provider_env_usa_env_name_do_catalogo(editor):
    catalog.create_provider("minha-ia", "Minha IA", "openai-compatible", "https://api.minha.ai/v1", actor=None)
    from appaiforge.db import session_scope

    with session_scope() as s:
        s.add(ProviderKey(provider="minha-ia", key_encrypted=encrypt_secret("segredo")))
    assert _provider_env("minha-ia") == {"MINHA_IA_API_KEY": "segredo"}
    assert _provider_env("glm") == {}  # preset sem chave cadastrada


@pytest.fixture()
def target(live_pg):
    return live_pg


def test_nome_tool_com_descricao_e_read_only(editor, tmp_path, target, active_connection):
    system = create_system(editor, "T", "prov-tool-ro")
    active_connection(
        system, "analytics", host=target["host"], port=target["port"], database=target["database"],
        username=target["username"], password=target["password"], description="Dados analíticos", mode="read_only",
    )
    config = _config(tmp_path, system)
    mcp_keys = list(config["mcp"].keys())
    assert mcp_keys == ["analytics [Dados analíticos] (somente-leitura)"]
    assert config["mcp"][mcp_keys[0]]["type"] == "remote"


def test_nome_tool_com_descricao_sem_read_only(editor, tmp_path, target, active_connection):
    system = create_system(editor, "T2", "prov-tool-rw")
    active_connection(
        system, "operacional", host=target["host"], port=target["port"], database=target["database"],
        username=target["username"], password=target["password"], description="Banco principal", mode="read_write",
    )
    config = _config(tmp_path, system)
    mcp_keys = list(config["mcp"].keys())
    assert mcp_keys == ["operacional [Banco principal]"]
    assert config["mcp"][mcp_keys[0]]["type"] == "remote"


def test_nome_tool_sem_descricao_sem_read_only(editor, tmp_path, target, active_connection):
    system = create_system(editor, "T3", "prov-tool-plain")
    active_connection(
        system, "simples", host=target["host"], port=target["port"], database=target["database"],
        username=target["username"], password=target["password"],
    )
    config = _config(tmp_path, system)
    mcp_keys = list(config["mcp"].keys())
    assert mcp_keys == ["simples"]
    assert config["mcp"]["simples"]["type"] == "remote"


def test_mcp_remoto_aponta_para_o_sidecar_sem_dsn_nem_credencial(editor, tmp_path, target, active_connection):
    """change agent-db-access-via-mcp-only, D2: a ferramenta é um MCP remoto servido pelo
    sidecar (porta `mcp_port`); a configuração do agente não tem DSN nem credencial."""
    from appaiforge.provisioning import db_connections_manifest

    system = create_system(editor, "LOOP", "prov-loopback")
    active_connection(
        system, "vendas", host=target["host"], port=target["port"], database=target["database"],
        username=target["username"], password=target["password"],
    )
    manifest = db_connections_manifest(system.id)
    write_opencode_config(system, str(tmp_path), manifest)
    with open(tmp_path / "opencode.json") as f:
        config = json.load(f)

    entry = config["mcp"]["vendas"]
    assert entry == {"type": "remote", "url": f"http://127.0.0.1:{manifest[0]['mcp_port']}/mcp", "enabled": True}
    raw = json.dumps(config)
    assert target["password"] not in raw and "postgresql://" not in raw


# ---------- permission.bash: globs de SQL (task 7.1) ----------

def test_permission_bash_tem_globs_de_sql_em_modo_shadow(editor, tmp_path, monkeypatch):
    """Em sombra, os globs continuam — cinto-e-suspensório enquanto o proxy
    no data plane não foi validado em uso real (D5). Shadow não é mais o
    default da plataforma (task 7.3) — monkeypatch explícito aqui."""
    monkeypatch.setenv("APPAIFORGE_DB_GATE_MODE", "shadow")
    get_settings.cache_clear()
    try:
        system = create_system(editor, "SHDW", "prov-shadow-globs")
        config = _config(tmp_path, system)
        bash_perm = config["permission"]["bash"]
        assert bash_perm["*DELETE FROM*"] == "ask"
        assert bash_perm["*DROP TABLE*"] == "ask"
        assert bash_perm["*"] == "allow"
    finally:
        get_settings.cache_clear()


def test_permission_bash_sem_globs_de_sql_em_modo_enforce(editor, tmp_path, monkeypatch):
    """Enforce: o proxy já é o único gate de SQL — perguntar nos globs
    seria atrito duplicado (task 7.1)."""
    monkeypatch.setenv("APPAIFORGE_DB_GATE_MODE", "enforce")
    get_settings.cache_clear()
    try:
        system = create_system(editor, "ENF", "prov-enforce-globs")
        config = _config(tmp_path, system)
        assert config["permission"]["bash"] == {"*": "allow"}
    finally:
        get_settings.cache_clear()


def test_permission_bash_e_enforce_por_padrao_sem_env(editor, tmp_path):
    """Task 7.3: enforce virou o default da plataforma — sem nenhuma env
    var setada, um sistema novo já nasce sem os globs de SQL no
    permission.bash (o proxy no data plane é o único gate de verdade)."""
    assert get_settings().db_gate_mode == "enforce"
    system = create_system(editor, "DFLT", "prov-enforce-padrao")
    config = _config(tmp_path, system)
    assert config["permission"]["bash"] == {"*": "allow"}


def test_permission_external_directory_e_sempre_allow(editor, tmp_path):
    """Pedido do operador: o agente dispara 'external_directory' sobretudo
    com caminho absoluto já dentro do próprio workspace (falso-positivo) —
    allow incondicional, independente do modo do gate de banco."""
    system = create_system(editor, "EXTDIR", "prov-external-directory")
    config = _config(tmp_path, system)
    assert config["permission"]["external_directory"] == "allow"


def test_opencode_carrega_agents_md_do_workspace_por_instructions(editor, tmp_path):
    """O agente roda com cwd=/opencode-config (fora do workspace), então só lê as guidelines
    se a config apontar o AGENTS.md explicitamente (change fix-opencode-load-agents-md)."""
    system = create_system(editor, "INSTR", "prov-instructions")
    config = _config(tmp_path, system)
    assert config["instructions"] == ["/workspace/AGENTS.md"]


def test_write_opencode_config_grava_em_config_dir_nao_no_workspace(editor, tmp_path):
    import os

    config_dir = tmp_path / "config"
    workspace_dir = tmp_path / "workspace"
    workspace_dir.mkdir()

    system = create_system(editor, "ISO", "prov-iso")
    write_opencode_config(system, str(config_dir), [])

    assert os.path.isfile(config_dir / "opencode.json"), "opencode.json deve estar em config_dir"
    assert not os.path.exists(workspace_dir / "opencode.json"), "opencode.json NÃO deve estar no workspace_dir"

def test_write_agent_profile_sem_segredo(editor, tmp_path):
    from appaiforge.provisioning import write_agent_profile

    system = create_system(editor, "PERF", "prov-perfil")
    payload = write_agent_profile(system, str(tmp_path), [])

    with open(tmp_path / "agent-profile.json") as f:
        on_disk = json.load(f)
    assert on_disk == payload
    assert on_disk["credential_env"] == "ZHIPU_API_KEY"  # glm é o padrão; resolvido, não "from_provider"
    serialized = json.dumps(on_disk)
    assert "from_provider" not in serialized
    # nenhum valor de segredo: nem chave de provedor, nem connection string
    assert "api.z.ai" not in serialized
    assert "://" not in serialized


def test_write_agent_profile_declara_comando_cwd_e_porta(editor, tmp_path):
    from appaiforge.provisioning import write_agent_profile

    system = create_system(editor, "PERF2", "prov-perfil-2")
    payload = write_agent_profile(system, str(tmp_path), [])

    assert payload["command"][0] == "opencode"
    assert payload["cwd"] == "/opencode-config"
    assert payload["harness_port"] == 4096


# ---------- portas TCP do Landlock de rede (etapa 5, change agent-network-perimeter) ----------

def test_connect_tcp_ports_libera_so_as_portas_mcp_do_manifesto(editor, tmp_path):
    """change agent-db-access-via-mcp-only, D3: o agente alcança só o MCP de cada conexão;
    nenhuma porta do proxy de banco (agente ou app) entra na lista — é isso que faz do MCP
    o único caminho do agente até o banco. As mesmas portas vão em `wait_tcp_ports` (D8)."""
    from appaiforge.provisioning import write_agent_profile

    system = create_system(editor, "NET1", "prov-net-manifesto")
    manifest = [
        {"name": "vendas", "kind": "postgres", "agent_port": 15400, "app_port": 15401, "mcp_port": 15450},
        {"name": "fiscal", "kind": "mysql", "agent_port": 15402, "app_port": 15403, "mcp_port": 15451},
        {"name": "bq", "kind": "bigquery", "mcp_port": 15452},
    ]
    payload = write_agent_profile(system, str(tmp_path), manifest)

    for port in (15450, 15451, 15452):
        assert port in payload["connect_tcp_ports"]
    for port in (15400, 15401, 15402, 15403):
        assert port not in payload["connect_tcp_ports"]
    assert payload["wait_tcp_ports"] == [15450, 15451, 15452]
    assert 53 not in payload["connect_tcp_ports"]  # quem resolve nomes é o proxy de saída
    # 443/80 saíram da lista estática (change agent-https-forward-proxy) — só
    # a porta do proxy HTTP(S) de saída continua liberada pra essa faixa
    assert 443 not in payload["connect_tcp_ports"]
    assert 80 not in payload["connect_tcp_ports"]
    from appaiforge.provisioning import HTTPS_PROXY_PORT

    assert HTTPS_PROXY_PORT in payload["connect_tcp_ports"]


def test_connect_tcp_ports_sem_manifesto_mantem_so_as_estaticas(editor, tmp_path):
    from appaiforge.provisioning import HTTPS_PROXY_PORT, write_agent_profile

    system = create_system(editor, "NET2", "prov-net-vazio")
    payload = write_agent_profile(system, str(tmp_path), [])

    assert payload["connect_tcp_ports"] == [HTTPS_PROXY_PORT]
    assert payload["wait_tcp_ports"] == []


def test_broker_so_e_alcancado_pelo_proxy_de_saida(editor, tmp_path, monkeypatch):
    """A regra do Landlock é por porta: liberar a do broker abriria a mesma porta em qualquer host."""
    monkeypatch.setenv("APPAIFORGE_INFERENCE_BROKER_ENABLED", "true")
    monkeypatch.setenv("APPAIFORGE_INFERENCE_BROKER_URL", "http://broker:4001")
    get_settings.cache_clear()
    try:
        from appaiforge.provisioning import default_https_allowlist, write_agent_profile

        system = create_system(editor, "NET3", "prov-net-broker")
        payload = write_agent_profile(system, str(tmp_path), [])
        assert 4001 not in payload["connect_tcp_ports"]
        assert ("broker", 4001) in default_https_allowlist(system)
    finally:
        get_settings.cache_clear()


def test_connect_tcp_ports_sem_broker_habilitado_nao_inclui_porta_dele(editor, tmp_path):
    from appaiforge.provisioning import write_agent_profile

    system = create_system(editor, "NET4", "prov-net-sem-broker")
    payload = write_agent_profile(system, str(tmp_path), [])
    assert 4001 not in payload["connect_tcp_ports"]


def test_bind_tcp_ports_e_so_a_porta_do_harness(editor, tmp_path):
    """O agente confinado nunca precisa escutar além da porta do próprio
    opencode serve — a porta da app (8080) é aberta pelo processo da app
    gerada, que roda fora do confinamento (inalterado nesta change). Desde a
    change authenticate-agent-harness-api o opencode escuta na porta interna
    (4097); a 4096 é do proxy autenticador do supervisor, fora do confinamento."""
    from appaiforge.provisioning import write_agent_profile

    system = create_system(editor, "NET5", "prov-net-bind")
    payload = write_agent_profile(system, str(tmp_path), [])
    assert payload["bind_tcp_ports"] == [4097]


def test_provision_system_passa_aidb_agent_profile_no_env(editor, tmp_path, monkeypatch):
    """O container recebe AIDB_AGENT_PROFILE apontando para o perfil no mount
    somente-leitura; o supervisor não embute nenhum caminho literal de agente."""
    import docker

    class FakeContainer:
        id = "fake-id"

    calls = []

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
    from appaiforge.config import get_settings

    get_settings.cache_clear()
    try:
        from appaiforge.provisioning import provision_system

        system = create_system(editor, "ENV", "prov-env")
        provision_system(system)
    finally:
        get_settings.cache_clear()

    # "volumes" só está presente na chamada do container do sistema — as dos
    # sidecars (dbgate, proxy HTTP(S)) não montam volume nenhum
    captured = next(c for c in calls if "volumes" in c)
    assert captured["environment"]["AIDB_AGENT_PROFILE"] == "/opencode-config/agent-profile.json"
    assert "ANTHROPIC_API_KEY" not in captured["environment"]  # sem chave real injetada à toa


def test_provision_system_falha_explicita_em_config_format_desconhecido(editor, tmp_path, monkeypatch):
    """change generalize-agent-runtime-plumbing: um config_format sem writer
    registrado é falha explícita no provisionamento, nunca um fallback
    silencioso (mesmo princípio do perfil ausente no supervisor, ADR 0018)."""
    import docker

    from appaiforge.agent_profiles import PROFILES, UnknownProfile
    from appaiforge.provisioning import provision_system

    monkeypatch.setitem(PROFILES, "sem-writer", {**PROFILES["opencode"], "config_format": "formato-desconhecido"})
    system = create_system(editor, "SemWriter", "prov-sem-writer", agent_profile="sem-writer")

    class FakeContainers:
        def get(self, name):
            raise docker.errors.NotFound("not found")

    class FakeNetworks:
        def get(self, name):
            raise docker.errors.NotFound("not found")

        def create(self, name, driver=None):
            pass

    class FakeClient:
        containers = FakeContainers()
        networks = FakeNetworks()

    monkeypatch.setattr("appaiforge.provisioning._docker", lambda: FakeClient())
    monkeypatch.setenv("APPAIFORGE_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    monkeypatch.setenv("APPAIFORGE_HOST_WORKSPACES_DIR", str(tmp_path / "host-workspaces"))
    monkeypatch.setenv("APPAIFORGE_CONFIGS_DIR", str(tmp_path / "configs"))
    monkeypatch.setenv("APPAIFORGE_HOST_CONFIG_DIR", str(tmp_path / "host-configs"))
    get_settings.cache_clear()
    try:
        with pytest.raises(UnknownProfile):
            provision_system(system)
    finally:
        get_settings.cache_clear()


def _provision_with_fake_docker(system, tmp_path, monkeypatch):
    """Monta um provision_system() que não toca o daemon Docker; devolve os
    kwargs que seriam passados a client.containers.run()."""
    import docker

    class FakeContainer:
        id = "fake-id"

    calls = []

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
    from appaiforge.config import get_settings

    get_settings.cache_clear()
    try:
        from appaiforge.provisioning import provision_system

        provision_system(system)
    finally:
        get_settings.cache_clear()
    # "volumes" só está presente na chamada do container do sistema — as dos
    # sidecars (dbgate, proxy HTTP(S)) não montam volume nenhum
    return next(c for c in calls if "volumes" in c)


def test_sistema_reduzido_recebe_identidade_nao_root(editor, tmp_path, monkeypatch):
    system = create_system(editor, "RED", "prov-reduced")
    kwargs = _provision_with_fake_docker(system, tmp_path, monkeypatch)
    assert kwargs["user"] == "1000:1000"
    assert kwargs["cap_drop"] == ["ALL"]
    assert kwargs["security_opt"] == ["no-new-privileges"]


def test_sistema_legacy_sobe_como_root_explicito(editor, tmp_path, monkeypatch):
    from appaiforge.models import ExecutionMode
    from appaiforge.db import session_scope
    from appaiforge.models import System as SystemModel

    system = create_system(editor, "OLD", "prov-legacy")
    with session_scope() as s:
        s.get(SystemModel, system.id).execution_mode = ExecutionMode.legacy
    system.execution_mode = ExecutionMode.legacy

    kwargs = _provision_with_fake_docker(system, tmp_path, monkeypatch)
    assert kwargs["user"] == "root"
    assert "cap_drop" not in kwargs
    assert "security_opt" not in kwargs


def test_teto_de_processos_configuravel_chega_ao_container(editor, tmp_path, monkeypatch):
    monkeypatch.setenv("APPAIFORGE_CONTAINER_PIDS_LIMIT", "77")
    system = create_system(editor, "PIDS", "prov-pids")
    kwargs = _provision_with_fake_docker(system, tmp_path, monkeypatch)
    assert kwargs["pids_limit"] == 77


def test_workspace_de_sistema_reduzido_pertence_ao_usuario_do_agente(editor, tmp_path, monkeypatch):
    system = create_system(editor, "CHOWN", "prov-chown")
    _provision_with_fake_docker(system, tmp_path, monkeypatch)
    workspace = tmp_path / "workspaces" / system.slug
    st = workspace.stat()
    assert (st.st_uid, st.st_gid) == (1000, 1000)


def test_broker_ligado_aponta_config_para_o_broker(editor, tmp_path, monkeypatch):
    monkeypatch.setenv("APPAIFORGE_INFERENCE_BROKER_ENABLED", "true")
    monkeypatch.setenv("APPAIFORGE_INFERENCE_BROKER_URL", "http://broker:4001")
    get_settings.cache_clear()

    glm = create_system(editor, "BG", "prov-broker-glm")
    assert _config(tmp_path, glm)["provider"]["zhipuai"]["options"]["baseURL"] == "http://broker:4001/v1"

    anthropic = create_system(admin_user(), "BA", "prov-broker-anthropic", provider="anthropic", model="claude-3-5-sonnet-latest")
    assert _config(tmp_path, anthropic)["provider"]["anthropic"]["options"]["baseURL"] == "http://broker:4001"

    assert _broker_base("zhipuai") == "http://broker:4001/v1"
    assert _broker_base("anthropic") == "http://broker:4001"


def test_broker_credential_env_injeta_token_e_nao_chave(editor, monkeypatch):
    monkeypatch.setenv("APPAIFORGE_INFERENCE_BROKER_ENABLED", "true")
    get_settings.cache_clear()
    system = create_system(editor, "BT", "prov-broker-token")
    env_name = resolve_credential_env(get_profile(), system.provider)
    env = _broker_credential_env(system)
    assert set(env) == {env_name}
    assert env[env_name] == inference_token.token_for_system(system)
    assert env[env_name] != "chave-real-do-provedor"


# ---------- manifesto do sidecar de gate de banco (task 5.1/5.2) ----------

def test_db_connections_manifest_inclui_bigquery_com_mcp_e_gateway(editor, target, active_connection):
    from appaiforge.db import session_scope
    from appaiforge.models import DbConnection
    from appaiforge.provisioning import db_connections_manifest
    from appaiforge.security import encrypt_secret

    system = create_system(editor, "MAN", "prov-manifest")
    active_connection(
        system, "pg1", host=target["host"], port=target["port"], database=target["database"],
        username=target["username"], password=target["password"],
    )
    active_connection(
        system, "bq1", kind="bigquery", host="meuproj", port=0, database="meudataset",
        username="sa@meuproj.iam.gserviceaccount.com", password="{}",
    )

    manifest = db_connections_manifest(system.id)
    assert [m["name"] for m in manifest] == ["pg1", "bq1"]
    pg, bq = manifest
    assert {"agent_port", "app_port", "mcp_port"} <= set(pg)
    # BigQuery não tem proxy de wire protocol: porta do MCP e a do gateway da app, sem listener
    # de agente (change bigquery-credential-out-of-app, D6)
    assert bq["kind"] == "bigquery" and "agent_port" not in bq
    assert bq["app_port"] not in (pg["agent_port"], pg["app_port"])
    assert bq["dsn"].startswith("bigquery://meuproj/meudataset")
    assert pg["mcp_port"] != bq["mcp_port"]


def test_db_connections_manifest_portas_distintas_e_pares_agente_app(editor, target, active_connection):
    from appaiforge.provisioning import DB_GATE_PORT_BASE, db_connections_manifest

    system = create_system(editor, "MAN2", "prov-manifest-portas")
    active_connection(
        system, "c1", host=target["host"], port=target["port"], database=target["database"],
        username=target["username"], password=target["password"],
    )
    active_connection(
        system, "c2", host=target["host"], port=target["port"], database=target["database"],
        username=target["username"], password=target["password"],
    )

    manifest = db_connections_manifest(system.id)
    assert len(manifest) == 2
    ports = [p for m in manifest for p in (m["agent_port"], m["app_port"])]
    assert len(ports) == len(set(ports)), "portas não podem colidir entre conexões do mesmo sistema"
    for m in manifest:
        assert m["app_port"] == m["agent_port"] + 1
        assert m["agent_port"] >= DB_GATE_PORT_BASE
        assert m["dsn"].startswith("postgresql://") and target["username"] in m["dsn"]  # credencial real, só pro sidecar
    from appaiforge.provisioning import DB_MCP_PORT_BASE

    mcp_ports = [m["mcp_port"] for m in manifest]
    assert mcp_ports == [DB_MCP_PORT_BASE, DB_MCP_PORT_BASE + 1]
    assert not set(mcp_ports) & set(ports)


def test_dbgate_sidecar_name_deriva_do_nome_do_container_do_sistema():
    from appaiforge.edge import system_container_name
    from appaiforge.provisioning import dbgate_sidecar_name

    assert dbgate_sidecar_name("meu-sistema") == f"{system_container_name('meu-sistema')}-dbgate"
