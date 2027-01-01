"""Provisionamento de sistemas, agnóstico de driver (ADR 0012/0013; specs container-lifecycle,
db-connections; change `add-kubernetes-driver` para a extração do driver).

Uma unidade de execução por sistema (container Docker ou Pod Kubernetes, a depender do driver
ativo — `appaiforge.drivers.get_driver()`): workspace e config persistentes, env com credenciais,
limites de recursos, política de reinício e reconciliação. Este módulo cuida só da parte
agnóstica (env, config, manifesto de conexões); a criação/remoção/reconciliação da unidade de
execução em si fica no driver. Também gera o opencode.json com provedor/modelo e um MCP server
por conexão (task 5.4).
"""

import functools
import hashlib
import json
import logging
import os
import re
import ssl
import threading

import docker
from afsupervisor.sandbox import landlock_abi
from sqlalchemy import func, select, update

from . import telemetry
from .config import get_settings
from .db import session_scope
from .edge import publish_app, system_container_name, unpublish_app
from .models import ChatSession, ExecutionMode, ProviderKey, System, SystemStatus, User
from .rbac import require_configurator
from .security import decrypt_secret
from .services.connections import connection_string, get_connection_secret

log = logging.getLogger(__name__)
_telemetry_log = telemetry.get_logger()

# Trava por sistema das operações que criam, recriam ou removem a unidade de execução (change
# `portal-reconcile-loop`, design D3). Reentrante: a reconciliação segura a trava e chama
# `provision_system`, que a pega de novo. Não é `git_sync.system_lock`, que protege operações git
# longas que não conflitam com recriar a unidade.
_operation_locks: dict[str, threading.RLock] = {}
_operation_locks_guard = threading.Lock()


def system_operation_lock(system_id: str) -> threading.RLock:
    """Trava das operações sobre a unidade de execução de um sistema, neste processo."""
    with _operation_locks_guard:
        return _operation_locks.setdefault(system_id, threading.RLock())


def _holding_system_lock(fn):
    """Roda `fn(system, ...)` segurando `system_operation_lock(system.id)` (espera a vez)."""

    @functools.wraps(fn)
    def wrapper(system, *args, **kwargs):
        with system_operation_lock(system.id):
            return fn(system, *args, **kwargs)

    return wrapper

# Faixa de portas de loopback do sidecar de gate de banco (etapa 4 do
# confinamento, change db-proxy-gate-data-plane) — cada sistema tem seu
# próprio netns (o sidecar entra nele via `network_mode: container:<id>`),
# então a faixa pode se repetir entre sistemas sem colidir. Fora de 5432/3306
# (portas "reais" dos bancos) para nunca ser confundida com elas em debug.
DB_GATE_PORT_BASE = 15400

# Faixa de portas de loopback do MCP de banco servido pelo sidecar (change
# agent-db-access-via-mcp-only, D1) — uma por conexão ativa, inclusive BigQuery. São as
# únicas portas de banco que o Landlock libera ao agente.
DB_MCP_PORT_BASE = 15450

# Porta de loopback do proxy HTTP(S) de saída (change agent-https-forward-proxy)
# — uma só por sistema (ao contrário do proxy de banco, não há "uma por
# conexão"), fora da faixa do DB_GATE_PORT_BASE pra nunca colidir mesmo com
# muitas conexões cadastradas num sistema.
HTTPS_PROXY_PORT = 15500

# Guidelines da plataforma no workspace, visto de dentro da unidade de execução: os dois drivers
# montam o workspace em /workspace e `guidelines.materialize` grava o AGENTS.md na raiz.
WORKSPACE_AGENTS_MD = "/workspace/AGENTS.md"


class CapacityReached(Exception):
    pass


class SandboxUnavailable(Exception):
    """Host sem suporte a Landlock e `require_sandbox` ligado (produção)."""

    pass


def decide_execution_mode() -> tuple[ExecutionMode, str]:
    """Modo de execução de um sistema novo, pela sonda de Landlock do host
    (capability agent-sandbox, etapa 2 do confinamento).

    Chamado por `services.systems.create_system` no momento em que a linha
    é criada — nunca em `provision_system`, que só consome o modo já
    persistido. Devolve (modo, aviso); aviso é "" quando não há degradação
    a comunicar. Levanta `SandboxUnavailable` quando o host não suporta
    Landlock e `settings.require_sandbox` é `True`: a chamadora não deve
    criar a linha do sistema nesse caso, para não prometer um confinamento
    que o host não tem como entregar."""
    if landlock_abi() > 0:
        return ExecutionMode.sandboxed, ""
    settings = get_settings()
    if settings.require_sandbox:
        raise SandboxUnavailable(
            "host sem suporte a Landlock; defina APPAIFORGE_REQUIRE_SANDBOX=false "
            "para permitir sistemas em modo reduced neste host"
        )
    return (
        ExecutionMode.reduced,
        "sistema criado em modo reduced: host sem suporte a Landlock (confinamento desligado)",
    )


def _docker() -> docker.DockerClient:
    return docker.from_env()


def ensure_network() -> None:
    """Delega ao driver ativo (change `add-kubernetes-driver`, task 1.2) — pro driver Docker,
    garante a rede bridge compartilhada; outro driver garante o que precisar (ex.: namespace)."""
    from .drivers import get_driver

    get_driver().ensure_ready()


def _provider_env(provider: str) -> dict[str, str]:
    """Env da chave do provedor, com o nome que o opencode espera (ADR 0004)."""
    from .services import catalog

    provider_def = catalog.get_provider(provider)
    env_name = provider_def["env_name"] if provider_def else f"{provider.upper()}_API_KEY"
    env: dict[str, str] = {}
    with session_scope() as s:
        key = s.get(ProviderKey, provider)
        if key is not None:
            env[env_name] = decrypt_secret(key.key_encrypted)
    return env


def _broker_base(agent: str) -> str:
    """BaseURL do broker vista pelo container do agente. A CLI do Claude acrescenta `/v1/messages`; o
    opencode acrescenta só a rota (`/messages`, `/responses`), também no provedor Anthropic."""
    base = get_settings().inference_broker_url.rstrip("/")
    return base if agent == "claude-code" else f"{base}/v1"


def _broker_credential_env(system: System) -> dict[str, str]:
    """Token opaco na env de credencial do perfil, no lugar da chave real."""
    from . import inference_token
    from .agent_profiles import get_profile, resolve_credential_env

    env_name = resolve_credential_env(get_profile(system.agent_profile), system.provider)
    return {env_name: inference_token.token_for_system(system)}


def _broker_connect_port() -> int:
    """Porta do broker de inferência, para a política de rede do Pod no Kubernetes: quem conecta
    nela é o proxy de saída, nunca o agente direto."""
    from urllib.parse import urlparse

    parsed = urlparse(get_settings().inference_broker_url)
    return parsed.port or (443 if parsed.scheme == "https" else 80)


def _broker_destination() -> tuple[str, int]:
    """Host:porta do broker de inferência, para a allow-list do proxy
    HTTP(S) de saída (change `agent-https-forward-proxy`, D2) — diferente
    de `_broker_connect_port` (só a porta, pro Landlock que é agnóstico de
    endereço), aqui o host importa: a allow-list deste proxy é por
    `host:porta`, não só porta."""
    from urllib.parse import urlparse

    parsed = urlparse(get_settings().inference_broker_url)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return parsed.hostname or "broker", port


# Registros de pacote tocados por `pip`/`npm`/`uv` numa instalação comum —
# confirmado por spike real (design.md, task 1.2): nenhum CDN/mirror extra
# apareceu para `requests`/`left-pad`/`httpx`. Não cobre instalação direto
# de git (risco já registrado no design).
PACKAGE_REGISTRY_HOSTS: tuple[tuple[str, int], ...] = (
    ("pypi.org", 443),
    ("files.pythonhosted.org", 443),
    ("registry.npmjs.org", 443),
)


def broker_allowlist(system: System) -> list[tuple[str, int]]:
    """Broker de inferência, quando ligado e o sistema tem agente."""
    if not get_settings().inference_broker_enabled or getattr(system, "kind", "agent") == "deploy_only":
        return []
    return [_broker_destination()]


def default_https_allowlist(system: System) -> list[tuple[str, int]]:
    """Allow-list padrão (D2) do proxy HTTP(S) de saída pra um sistema: o
    host do provedor de LLM configurado quando o broker de inferência está
    desligado (global, `inference_broker_enabled`), OU `host:porta` do
    broker quando está ligado — nunca os dois, porque o endpoint que o
    agente usa (etapa 3) só aponta pra um dos dois — mais os registros de
    pacote, iguais para todo sistema."""
    entries: list[tuple[str, int]] = list(PACKAGE_REGISTRY_HOSTS)
    if getattr(system, "kind", "agent") == "deploy_only":
        # sem agente, sem destino de LLM (change add-deploy-only-system, D2)
        return entries
    if get_settings().inference_broker_enabled:
        entries.append(_broker_destination())
    else:
        from .services import catalog

        provider = catalog.get_provider(system.provider)
        if provider is not None:
            host = catalog.provider_host(provider)
            if host:
                entries.append((host, 443))
    return entries


_LOOPBACK_SCHEMES = {"postgres": "postgresql", "mysql": "mysql"}


def _loopback_dsn(kind: str, port: int, database: str) -> str:
    """DSN de loopback sem usuário nem senha (task 5.2) — o proxy injeta a
    credencial real do lado de dentro (sidecar), o container do sistema não
    tem nada a vazar."""
    scheme = _LOOPBACK_SCHEMES.get(kind, "postgresql")
    return f"{scheme}://127.0.0.1:{port}/{database}"


_PROXIED_KINDS = ("postgres", "mysql")


def db_connections_manifest(system_id: str) -> list[dict]:
    """Conexões ativas no sistema com a credencial real — vai só no env do sidecar (task
    5.1/5.2), nunca no do sistema.

    Postgres/MySQL ganham as duas portas de loopback do proxy (agente/app, D4). Toda conexão,
    inclusive BigQuery, ganha a porta do MCP de banco que o sidecar serve (`mcp_port`, change
    agent-db-access-via-mcp-only, D1/D7). BigQuery não tem proxy de wire protocol (é HTTPS): ganha
    só a `app_port` do par, onde o sidecar serve o gateway HTTP da app (change
    bigquery-credential-out-of-app, D1/D6); o slot de agente do par fica sem uso.

    Desde a change add-db-manager-role (D6, D8) a entrada é identificada pelo alias da
    ativação, e leva o modo vigente: o sidecar libera DDL no listener do agente só em
    `schema_admin`."""
    from .services.connections import active_connections

    manifest = []
    proxied_index = 0
    for i, active in enumerate(active_connections(system_id)):
        conn, secret = get_connection_secret(active.connection_id)
        entry = {
            "name": active.alias,
            "kind": active.kind,
            "dsn": connection_string(conn, secret),
            "database": active.database,
            "mcp_port": DB_MCP_PORT_BASE + i,
            "mode": active.mode,
        }
        if active.kind in _PROXIED_KINDS:
            agent_port = DB_GATE_PORT_BASE + proxied_index * 2
            entry["agent_port"] = agent_port
            entry["app_port"] = agent_port + 1
            proxied_index += 1
        elif active.kind == "bigquery":
            entry["app_port"] = DB_GATE_PORT_BASE + proxied_index * 2 + 1
            proxied_index += 1
        manifest.append(entry)
    return manifest


def _connection_env(system_id: str, manifest: list[dict]) -> dict[str, str]:
    """`DATABASE_URL_<ALIAS>` do container do sistema, sem credencial em nenhum tipo. Só
    conexões ativas que estão no manifesto do sidecar.

    - Postgres/MySQL: loopback na porta `app` do proxy (task 5.2).
    - BigQuery: `bigquery://<project>/<dataset>?user_supplied_client=True` mais
      `BIGQUERY_ENDPOINT_<ALIAS>`, o gateway HTTP do sidecar que põe o token da Service Account
      (change bigquery-credential-out-of-app, D4). A chave nunca entra neste env."""
    from .services.connections import active_connections

    manifest_by_name = {m["name"]: m for m in manifest}
    env: dict[str, str] = {}
    for active in active_connections(system_id):
        entry = manifest_by_name.get(active.alias)
        if entry is None or "app_port" not in entry:
            log.warning("conexão %s do sistema %s sem porta no sidecar; a app não a recebe",
                        active.alias, system_id)
            continue
        if active.kind == "bigquery":
            env[f"DATABASE_URL_{active.env_name}"] = (
                f"bigquery://{active.host}/{active.database}?user_supplied_client=True")
            env[f"BIGQUERY_ENDPOINT_{active.env_name}"] = f"http://127.0.0.1:{entry['app_port']}"
        else:
            env[f"DATABASE_URL_{active.env_name}"] = _loopback_dsn(active.kind, entry["app_port"], active.database)
    return env


def _app_denied_ports(manifest: list[dict]) -> str:
    """Portas de origem `agente` e do MCP de cada conexão, separadas por vírgula."""
    return ",".join(str(m[key]) for m in manifest for key in ("agent_port", "mcp_port") if key in m)


def _external_api_env(system_id: str) -> dict[str, str]:
    from .services.external_secrets import app_env

    return app_env(system_id)


def _env_name(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", name.upper())


_MODE_TOOL_SUFFIX = {"read_only": " (somente-leitura)", "schema_admin": " (DDL liberada)"}


def _mcp_url(port: int) -> str:
    return f"http://127.0.0.1:{port}/mcp"


def _agent_db_tools(system_id: str, manifest: list[dict]) -> list[tuple[str, str, str]]:
    """(alias, rótulo, URL do MCP no sidecar) de cada conexão ativa — o mesmo para os dois
    perfis de agente. O rótulo leva a descrição do catálogo e o modo vigente (spec "Contexto
    da conexão exposto ao agente"); a chave estável é o alias.

    Só endereço HTTP de loopback (change agent-db-access-via-mcp-only, D2): nenhum DSN nem
    credencial chega à configuração do agente. Conexão sem entrada no manifesto não ganha
    ferramenta — nunca há fallback para a credencial real."""
    from .services.connections import active_connections

    manifest_by_name = {m["name"]: m for m in manifest}
    tools = []
    for active in active_connections(system_id):
        entry = manifest_by_name.get(active.alias)
        if entry is None or "mcp_port" not in entry:
            log.warning("conexão %s sem MCP no manifesto do sistema %s; ferramenta omitida", active.alias, system_id)
            continue
        label = active.alias
        if active.description:
            label = f"{label} [{active.description}]"
        label += _MODE_TOOL_SUFFIX.get(active.mode, "")
        tools.append((active.alias, label, _mcp_url(entry["mcp_port"])))
    return tools


def _bash_permission_globs() -> dict[str, str]:
    """`permission.bash` do opencode.json (task 7.1, change db-proxy-gate-data-plane).

    Em modo `shadow` (default), os globs de SQL continuam pedindo permissão
    — cinto-e-suspensório enquanto o gate no data plane ainda não foi
    validado em uso real (D5, spike S5). Só em `enforce` eles somem: o
    proxy já é o único gate de SQL, perguntar de novo aqui seria atrito
    duplicado. `reply_gate` (`HarnessPort`) continua existindo nos dois
    modos — ele é o mecanismo genérico de resposta a `permission.asked` do
    opencode, usado por pedidos não-SQL (ex.: acesso a diretório fora do
    workspace), que esta mudança não tem nada a ver."""
    if get_settings().db_gate_mode == "enforce":
        return {"*": "allow"}
    return {
        "*": "allow",
        "*psql*": "ask",
        "*DELETE FROM*": "ask",
        "*UPDATE *SET*": "ask",
        "*DROP TABLE*": "ask",
        "*DROP DATABASE*": "ask",
        "*TRUNCATE*": "ask",
        "*ALTER TABLE*": "ask",
        "*INSERT INTO*": "ask",
    }


def write_opencode_config(system: System, config_dir: str, manifest: list[dict]) -> None:
    """Gera opencode.json do sistema: provedor/modelo + MCP por conexão.

    O MCP server (ferramenta do agente) usa o listener de origem `agente`
    do sidecar — DSN de loopback sem credencial para Postgres/MySQL
    (task 5.2); BigQuery segue com a credencial real (sem sidecar)."""
    from .services import catalog

    provider = catalog.get_provider(system.provider)
    provider_id = provider["provider_id"] if provider else system.provider
    mcp: dict = {}
    # MCP remoto servido pelo sidecar de banco (change agent-db-access-via-mcp-only, D2): é a
    # única ferramenta do agente para dados, com leitura e escrita conforme o modo da conexão
    for _alias, label, url in _agent_db_tools(system.id, manifest):
        mcp[label] = {"type": "remote", "url": url, "enabled": True}
    config = {
        "$schema": "https://opencode.ai/config.json",
        "model": f"{provider_id}/{system.model}",
        "mcp": mcp,
        # "allow" por pedido do operador: na prática o agente dispara isto sobretudo
        # com caminho absoluto que já está dentro do próprio workspace (falso-positivo
        # frequente), e o atrito de aprovar toda hora pesou mais que a barreira em si
        # — o filesystem fora do workspace ainda não tem confinamento real (Landlock
        # cobre só rede, etapa 5 do roadmap), então isto não piora o que já não
        # estava garantido por outra camada.
        "permission": {"bash": _bash_permission_globs(), "external_directory": "allow"},
        # O agente roda com cwd=/opencode-config, fora do workspace (para não carregar config
        # de projeto gravável por ele), então o opencode não acha o AGENTS.md sozinho: as
        # guidelines materializadas antes de cada execução só chegam ao modelo apontadas aqui.
        # `instructions` só injeta texto no prompt, não habilita config do workspace
        # (change fix-opencode-load-agents-md, verificado no opencode 1.19.5).
        "instructions": [WORKSPACE_AGENTS_MD],
    }
    if provider is not None and provider["kind"] == "openai-compatible":
        models = {m: {} for m in (provider["models"] or [])}
        models.setdefault(system.model, {})
        base_url = _broker_base("opencode") if get_settings().inference_broker_enabled else provider["base_url"]
        config["provider"] = {
            provider_id: {
                "npm": "@ai-sdk/openai-compatible",
                "name": provider["label"],
                # o opencode só procura a credencial no ambiente de um provedor que não conhece se a
                # variável for declarada; sem isto, chamava sem chave nenhuma
                "env": [provider["env_name"]],
                "options": {"baseURL": base_url},
                "models": models,
            }
        }
    else:
        if get_settings().inference_broker_enabled:
            base_url = _broker_base("opencode")
        else:
            base_url = provider["base_url"] if provider else None
            if not base_url and provider_id == "zhipuai":
                base_url = get_settings().glm_base_url
        block: dict = {}
        if base_url:
            block["options"] = {"baseURL": base_url}
        # O opencode só aceita modelos do catálogo embutido dele (models.dev), que não se
        # atualiza aqui porque o proxy de saída bloqueia o models.opencode.ai. A lista do portal
        # vem da API ao vivo do provedor e tem modelos novos que esse catálogo não conhece:
        # sem declará-lo, o agente recusava o prompt com "Model not found". Para um modelo
        # que o catálogo já conhece, a entrada vazia só se soma aos dados dele.
        if system.model:
            block["models"] = {system.model: {}}
        if block:
            config["provider"] = {provider_id: block}
    os.makedirs(config_dir, exist_ok=True)
    with open(os.path.join(config_dir, "opencode.json"), "w") as f:
        json.dump(config, f, indent=2)


def write_claude_code_config(system: System, config_dir: str, manifest: list[dict]) -> None:
    """Gera settings.json (D3) e, quando o sistema tem alguma conexão ativa,
    mcp-servers.json (D6) do sistema claude-code.

    settings.json: só `{"env": {"ANTHROPIC_BASE_URL": ...}}` — a credencial
    vai pela env do container (ANTHROPIC_API_KEY), nunca neste arquivo
    (spec agent-runtime, "Perfil não carrega segredo"). A CLI `claude` só
    fala o dialeto anthropic (sem modo OpenAI-compatible, ao contrário do
    opencode) — a baseURL é sempre a do broker nesse dialeto, independente
    de `system.provider`; sem broker, omite a chave e a CLI usa o endpoint
    padrão dela (api.anthropic.com).

    mcp-servers.json: achado da implementação (design.md D6) — sem isto o
    claude-code não teria nenhum jeito de ler o banco do sistema. Mesmo
    `gated-mcp` que `write_opencode_config` já usa (agnóstico de agente),
    uma entrada por conexão. Sistemas sem conexão nenhuma não ganham o
    arquivo — o shim só passa `--mcp-config` quando ele existe (task 2.4),
    pra não ligar `--strict-mcp-config` à toa num sistema sem ferramenta
    MCP nenhuma pra oferecer."""
    os.makedirs(config_dir, exist_ok=True)

    settings_payload: dict = {"env": {}}
    if get_settings().inference_broker_enabled:
        settings_payload["env"]["ANTHROPIC_BASE_URL"] = _broker_base("claude-code")
    with open(os.path.join(config_dir, "settings.json"), "w") as f:
        json.dump(settings_payload, f, indent=2)

    tools = _agent_db_tools(system.id, manifest)
    if not tools:
        return

    mcp_servers = {alias: {"type": "http", "url": url} for alias, _label, url in tools}
    with open(os.path.join(config_dir, "mcp-servers.json"), "w") as f:
        json.dump({"mcpServers": mcp_servers}, f, indent=2)


def _config_writers() -> dict:
    """Despacho do writer de config do agente por `profile["config_format"]`
    (change generalize-agent-runtime-plumbing) — um `config_format` sem
    entrada aqui é falha explícita no provisionamento, nunca um fallback
    silencioso pra outro writer.

    Resolvida a cada chamada (não num dict de módulo): testes substituem
    `provisioning.write_opencode_config`/`write_claude_code_config` via
    monkeypatch, e um dict de módulo guardaria a função original capturada
    na importação, imune a esse monkeypatch."""
    return {
        "opencode-json": write_opencode_config,
        "claude-code-settings": write_claude_code_config,
    }


def write_agent_profile(system: System, config_dir: str, manifest: list[dict]) -> dict:
    """Serializa o perfil de runtime do agente (capability agent-runtime) como
    JSON em config_dir, ao lado do config do agente. Contém só o NOME da env
    de credencial, nunca o valor de nenhum segredo.

    `connect_tcp_ports` combina a porta estática do perfil (53, DNS) com as
    calculadas para este sistema — a `mcp_port` de cada conexão do manifesto
    (o MCP de banco servido pelo sidecar; nenhuma porta do proxy de banco, change
    agent-db-access-via-mcp-only) e a porta do proxy HTTP(S) de saída (change
    agent-https-forward-proxy), as duas em loopback. A regra do Landlock é por porta, sem olhar o
    endereço: liberar a do broker ou a do DNS liberaria a mesma porta em qualquer host. O broker é
    alcançado pelo proxy, que confere host e porta e resolve os nomes. `bind_tcp_ports` é só a porta do próprio
    harness — o agente confinado nunca precisa escutar em outra (etapa 5,
    change agent-network-perimeter). `wait_tcp_ports` são as portas MCP que o
    supervisor espera ficarem prontas antes de subir o agente.

    `harness_auth` e os dois campos que o acompanham dizem ao supervisor como a API do agente é
    autenticada (change authenticate-agent-harness-api); o token em si nunca entra aqui nem na env do
    container, que recebe só o resumo SHA-256 dele. Com o proxy do supervisor na frente, o agente escuta na porta interna, e é
    ela (não a do harness) que entra em `bind_tcp_ports`."""
    from .agent_profiles import get_profile, resolve_credential_env

    profile = get_profile(system.agent_profile)
    # Só as portas do MCP de banco, nunca as do proxy (change agent-db-access-via-mcp-only, D3):
    # é o que torna o MCP o único caminho do agente até o banco.
    mcp_ports = [m["mcp_port"] for m in manifest if "mcp_port" in m]
    connect_tcp_ports = (
        list(profile.get("connect_tcp_ports", []))
        + mcp_ports
        + [HTTPS_PROXY_PORT]
    )
    payload = {
        "agent": profile["agent"],
        "command": profile["command"],
        "cwd": profile["cwd"],
        "config_path": profile["config_path"],
        "config_format": profile["config_format"],
        "credential_env": resolve_credential_env(profile, system.provider),
        "harness_port": profile["harness_port"],
        "harness_auth": profile["harness_auth"],
        "harness_backend_port": profile.get("harness_backend_port"),
        "backend_password_env": profile.get("backend_password_env"),
        "readable_paths": profile["readable_paths"],
        "writable_paths": profile["writable_paths"],
        "writable_files": profile.get("writable_files", []),
        "connect_tcp_ports": connect_tcp_ports,
        "bind_tcp_ports": [profile.get("harness_backend_port") or profile["harness_port"]],
        # o supervisor espera estes endpoints aceitarem conexão antes de subir o agente (D8)
        "wait_tcp_ports": mcp_ports,
    }
    os.makedirs(config_dir, exist_ok=True)
    with open(os.path.join(config_dir, "agent-profile.json"), "w") as f:
        json.dump(payload, f, indent=2)
    return payload


def refresh_connections(system: System) -> None:
    """Reaplica as conexões vigentes: recria o container (env + opencode.json
    são fixados na criação; o workspace persiste no volume)."""
    provision_system(system)
    publish_app(system)


@_holding_system_lock
def provision_system(system: System) -> str:
    """Cria a unidade de execução do sistema (container ou Pod, a depender do driver ativo —
    change `add-kubernetes-driver`); devolve o identificador opaco a persistir.

    Config e manifesto de conexões são agnósticos de driver: o portal escreve os arquivos no seu
    próprio diretório de config (settings.configs_dir/<slug>); como esse diretório chega até a
    unidade de execução (bind mount, PVC etc.) é responsabilidade do driver.

    Vale o sistema gravado no banco, relido com a trava: quem esperou a vez pode trazer um objeto de
    antes de, por exemplo, a internet ser desligada. Mudança só no objeto recebido não tem efeito.
    """
    from . import harness_auth
    from .agent_profiles import UnknownProfile, get_profile
    from .drivers import get_driver
    from .services.systems import KIND_AGENT, KIND_DEPLOY_ONLY, AgentNotAllowedHere, get_system, is_production

    current = get_system(system.id)
    if current is None:
        raise ValueError(f"sistema {system.id} não encontrado")
    system = current
    # Portal de produção nunca sobe agente (change add-deploy-only-system, D1)
    if system.kind == KIND_AGENT and is_production():
        raise AgentNotAllowedHere("este portal é de produção: sistemas com agente não são provisionados")
    settings = get_settings()
    profile = get_profile(system.agent_profile)
    _check_capacity(system.id)
    # container novo pode ter outro conjunto de comandos do agente (autocomplete do chat)
    from .services.agent_commands import invalidate as _invalidate_commands

    _invalidate_commands(system.id)
    ensure_network()
    driver = get_driver()

    # invalida sessões opencode abertas antes de recriar o container
    with session_scope() as s:
        s.execute(
            update(ChatSession)
            .where(ChatSession.system_id == system.id)
            .values(context_reset=True, harness_session_id=None)
        )

    portal_config_dir = os.path.join(settings.configs_dir, system.slug)
    manifest = db_connections_manifest(system.id)
    deploy_only = system.kind == KIND_DEPLOY_ONLY
    if deploy_only:
        # Sem agente (change add-deploy-only-system, D2): nada de config nem
        # perfil de agente; o diretório só existe porque o driver o monta.
        os.makedirs(portal_config_dir, exist_ok=True)
    else:
        try:
            config_writer = _config_writers()[profile["config_format"]]
        except KeyError:
            raise UnknownProfile(f"config_format '{profile['config_format']}' sem writer registrado")
        config_writer(system, portal_config_dir, manifest)
        write_agent_profile(system, portal_config_dir, manifest)

    external_api_env = _external_api_env(system.id)
    env = {
        "APP_IDENTITY_SECRET": system.identity_secret,
        "APPAIFORGE_SLUG": system.slug,
        "APP_PORT": str(settings.app_port),
        "APP_ROOT_PATH": f"/apps/{system.slug}",
        # Único ponto de entrada fixo do supervisor (ADR 0018, D2): todo o resto
        # do runtime do agente (comando, cwd, porta, credencial) vem de dentro
        # do arquivo que esta env aponta, não de constante nenhuma no supervisor.
        # O diretório em si vem do perfil (profile["config_mount_path"]), não
        # de um literal fixo (change generalize-agent-runtime-plumbing).
        **(
            {"AIDB_SYSTEM_KIND": KIND_DEPLOY_ONLY}
            if deploy_only
            else {"AIDB_AGENT_PROFILE": f"{profile['config_mount_path']}/agent-profile.json"}
        ),
        # Diz ao supervisor se ele deve instalar seccomp/Landlock antes do
        # exec do agente (capability agent-sandbox, etapa 2). O modo já está
        # fixado desde a criação do sistema; o supervisor só confia nele.
        "AIDB_EXECUTION_MODE": system.execution_mode.value,
        # Portas do sidecar de banco que são do agente: o supervisor as nega à app gerada, que só
        # alcança as de origem `app`.
        "AIDB_APP_DENIED_PORTS": _app_denied_ports(manifest),
        # API do agente (changes authenticate-agent-harness-api e
        # keep-harness-token-out-of-container): o container recebe só o SHA-256 do token de
        # serviço, que basta ao supervisor para conferir quem o apresenta. O token em si NUNCA
        # entra nesta env: todo processo criado por exec no container a herda. Sistema só
        # implantação não tem agente nem token.
        **(
            {} if deploy_only
            else {harness_auth.TOKEN_DIGEST_ENV: harness_auth.harness_token_digest(system.slug) or ""}
        ),
        # Convenção universal que pip/npm/uv/o cliente HTTP do agente já
        # respeitam (change agent-https-forward-proxy, D4) — 443/80 saíram
        # do Landlock estático (agent_profiles.py), então ferramenta que
        # ignora isto falha ao tentar conectar direto, fail-closed aceito.
        "HTTP_PROXY": f"http://127.0.0.1:{HTTPS_PROXY_PORT}",
        "HTTPS_PROXY": f"http://127.0.0.1:{HTTPS_PROXY_PORT}",
        # Com API externa ou conexão de banco ativa, o loopback fica fora do proxy de saída (o design
        # do proxy já previa "vazio ou loopback"): sem isto, clientes HTTP comuns mandavam a chamada
        # ao gateway ou ao MCP de banco (127.0.0.1, change agent-db-access-via-mcp-only) pelo proxy,
        # que a recusava com 403. O agente segue preso pelo Landlock por porta.
        "NO_PROXY": "127.0.0.1,localhost" if external_api_env or manifest else "",
        **(
            {}
            if deploy_only
            else _broker_credential_env(system)
            if settings.inference_broker_enabled
            else _provider_env(system.provider)
        ),
        **_connection_env(system.id, manifest),
        # APIs externas ativas (change gateway-de-segredos-externos): só o endereço local do gateway
        **external_api_env,
    }

    container_id = driver.provision(system, env=env, manifest=manifest)
    set_container(system.id, container_id)
    return container_id


def dbgate_test_env() -> dict[str, str]:
    """Env extra do sidecar de banco só para teste: com `BIGQUERY_EMULATOR_HOST` no env do portal
    (e2e com o emulador do BigQuery), o gateway e o MCP do BigQuery falam com o emulador, sem
    token (change bigquery-credential-out-of-app, D7). Em produção a variável não existe."""
    emulator = os.environ.get("BIGQUERY_EMULATOR_HOST", "")
    return {"BIGQUERY_EMULATOR_HOST": emulator} if emulator else {}


def dbgate_sidecar_name(slug: str) -> str:
    return f"{system_container_name(slug)}-dbgate"


def httpsproxy_sidecar_name(slug: str) -> str:
    return f"{system_container_name(slug)}-httpsproxy"


def apigateway_sidecar_name(slug: str) -> str:
    return f"{system_container_name(slug)}-apigw"


def api_gateway_sidecar_env(system: System, key: str) -> dict[str, str]:
    """Ambiente do sidecar do gateway de saída (change gateway-credencial-sob-demanda): `key` é a
    chave com que ele busca no portal as rotas, o estado da internet e as credenciais. Nada disso
    vai no ambiente, e por isso mudar qualquer um deles não recria o sidecar."""
    return {**api_gateway_sidecar_config(system.id), "APPAIFORGE_API_GATEWAY_KEY": key}


def api_gateway_config_fingerprint(config: dict[str, str]) -> str:
    """Resumo de `api_gateway_sidecar_config` e da imagem configurada, para o rótulo do sidecar."""
    content = {**config, "image": get_settings().base_image}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:16]


# Só marcador que ocupa a linha inteira, como o OpenSSL: num comentário ele não conta
_CERT_BEGIN_RE = re.compile(r"^-----BEGIN (?:X509 )?CERTIFICATE-----[ \t]*$", re.MULTILINE)
_CERT_RE = re.compile(r"^-----BEGIN (X509 )?CERTIFICATE-----[ \t]*\n.*?^-----END \1?CERTIFICATE-----",
                      re.DOTALL | re.MULTILINE)
# A CA vai numa variável de ambiente, e o Linux limita cada uma a 128 KiB
_MAX_CA_BYTES = 120_000
_unusable_ca: dict[str, str] = {}  # arquivo -> motivo já avisado, para não repetir o aviso a cada conferência


def _gateway_loads_ca(pem: str) -> bool:
    """O gateway sobe com esta CA? É a chamada que ele faz (`make_ssl_context`)."""
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=pem)
    except (ssl.SSLError, ValueError, TypeError):
        return False
    return True


def _read_extra_ca(path: str) -> tuple[str, str]:
    """Os certificados do arquivo, sem comentários nem o que mais houver nele, e o motivo de ele não
    servir ("" se serve). Arquivo vazio serve: é não ter CA adicional."""
    try:
        with open(path, encoding="utf-8") as f:
            content = f.read()
    except UnicodeDecodeError:
        return "", "não é UTF-8"
    except OSError as exc:
        return "", exc.strerror or type(exc).__name__
    if not content.strip():
        return "", ""
    blocks = [found.group() for found in _CERT_RE.finditer(content)]
    pem = "".join(f"{block}\n" for block in blocks)
    if len(pem.encode()) > _MAX_CA_BYTES:
        return "", f"os certificados passam de {_MAX_CA_BYTES} bytes; deixe só os da CA adicional"
    whole = len(_CERT_BEGIN_RE.findall(content)) == len(blocks)  # nenhum cortado
    if not blocks or not whole or not _gateway_loads_ca(pem):
        return "", "não tem só certificados PEM válidos"
    return pem, ""


def _gateway_extra_ca(current: str | None) -> str:
    """A CA adicional para o gateway. Um arquivo que não serve não troca a do gateway em execução
    (`current`), salvo se ela também não servir: esse gateway nem sobe, e precisa sair do laço."""
    path = get_settings().api_gateway_extra_ca_file
    if not path:
        return ""
    pem, problem = _read_extra_ca(path)
    if not problem:
        _unusable_ca.pop(path, None)
        return pem
    if current is None:
        log.warning("CA adicional do gateway sem uso em %s (%s); seguindo só com as CAs públicas", path, problem)
    elif _unusable_ca.get(path) != problem:
        log.warning("CA adicional do gateway sem uso em %s (%s); os gateways em execução seguem com a que têm, "
                    "se ela servir", path, problem)
    _unusable_ca[path] = problem
    return current if current and _gateway_loads_ca(current) else ""


def api_gateway_sidecar_config(system_id: str, current_ca: str | None = None) -> dict[str, str]:
    """A parte do ambiente do sidecar que vem da configuração do portal, sem a chave. Se ela mudar,
    a reconciliação troca o sidecar. `current_ca` é a CA adicional do sidecar que está sendo
    conferido: vale no lugar do arquivo que não serve, para isso não parecer uma mudança."""
    from .services.external_secrets import API_GATEWAY_PORT

    settings = get_settings()
    return {
        "SYSTEM_ID": system_id,
        "LISTEN_PORT": str(API_GATEWAY_PORT),
        "GATEWAY_ALLOW_PRIVATE_DESTINATIONS": "true" if settings.api_gateway_allow_private_destinations else "false",
        "GATEWAY_EXTRA_CA_PEM": _gateway_extra_ca(current_ca),
        "APPAIFORGE_PORTAL_INTERNAL_URL": settings.portal_internal_url,
    }


@_holding_system_lock
def refresh_api_gateway(system: System) -> None:
    """Deixa o sidecar do gateway como o sistema precisa, sem tocar o container dele: cria o ausente,
    troca o não vigente e remove o que ficou sem API ativa. No Kubernetes, só a política de rede é
    reaplicada. Delega ao driver ativo.

    Com a trava do sistema: duas trocas ao mesmo tempo girariam a chave uma da outra."""
    if not system.container_id:
        return
    from .drivers import get_driver

    get_driver().refresh_api_gateway(system)


@_holding_system_lock
def refresh_https_allowlist(system: System) -> None:
    """Aplica ao proxy HTTP(S) de saída a allow-list recalculada, sem tocar no agente (no Docker
    recria o sidecar; no Kubernetes troca a lista que ele relê) (change `agent-https-forward-proxy`, controles da seção 4)
    — bem mais leve que `refresh_connections` (que recria o container do
    sistema inteiro, interrompendo sessões): internet habilitada, modo
    restrito e a lista de domínios não mudam nenhuma env do container do
    agente, só a allow-list que o sidecar aplica.

    Delega ao driver ativo (change `add-kubernetes-driver`, task 1.2)."""
    if not system.container_id:
        return
    from .drivers import get_driver

    get_driver().refresh_https_allowlist(system)


def _check_capacity(system_id: str) -> None:
    settings = get_settings()
    with session_scope() as s:
        active = s.execute(
            select(func.count(System.id)).where(
                System.status.in_([SystemStatus.active, SystemStatus.provisioning]),
                System.id != system_id,
            )
        ).scalar_one()
    if active >= settings.max_systems:
        raise CapacityReached(f"teto de {settings.max_systems} sistemas simultâneos atingido")


def set_status_message(system_id: str, message: str) -> None:
    from .services.systems import set_status

    set_status(system_id, SystemStatus.active, message)


def set_container(system_id: str, container_id: str) -> None:
    from .services.systems import set_container as _set

    _set(system_id, container_id)


def healthcheck_url(system: System) -> str:
    """Delega ao driver ativo (change `add-kubernetes-driver`, task 1.2) — a URL interna pra
    alcançar a app varia por driver (DNS do bridge Docker vs. Service DNS do cluster)."""
    from .drivers import get_driver

    return get_driver().healthcheck_url(system)


def stop_and_remove(system: System) -> None:
    """Delega ao driver ativo (change `add-kubernetes-driver`, task 1.2)."""
    from .drivers import get_driver

    get_driver().remove(system)


def start_provisioning_thread(system_id: str) -> None:
    """Provisiona fora do request: thread daemon que atualiza o estado do sistema."""
    import threading

    def work() -> None:
        from .services.systems import get_system, set_status

        system = get_system(system_id)
        if system is None:
            return
        try:
            provision_system(system)
            set_status(system_id, SystemStatus.active, "")
            publish_app(system)
        except Exception as exc:
            log.exception("provisionamento falhou para %s", system.slug)
            set_status(system_id, SystemStatus.error, f"provisionamento falhou: {exc}")

    threading.Thread(target=work, daemon=True, name=f"provision-{system_id}").start()


def reconcile() -> None:
    """Uma passada de reconciliação: concilia o estado real das unidades de execução (container ou
    Pod, a depender do driver ativo) com o registrado no portal.

    Roda logo depois da subida do portal e a cada `reconcile_interval` segundos, em segundo plano
    (`start_reconcile_loop`, change `portal-reconcile-loop`). Para cada sistema não arquivado e
    fora de provisionamento:

    - unidade ausente — ou, no Kubernetes, Pod sem o container `git` ou com imagem/Secrets de pull
      divergentes da configuração — é recriada (`provision_system`) e a rota republicada; um
      sistema recriado com sucesso volta a ativo sem mensagem; falha ao recriar deixa em erro;
    - unidade presente: sidecars ausentes são recriados (driver Docker) e a rota é republicada. O
      gateway de saída não vigente (chave, configuração do portal, imagem base ou rede do container
      do sistema diferentes das atuais) é trocado, desde que a imagem esteja no host (a passada a
      baixa antes, se faltar e algum sistema a usar), e o que sobrou num sistema sem API externa
      ativa é removido. No Kubernetes o gateway é um container do Pod: ausente ou não vigente, o Pod é
      recriado; o que sobrou sem API ativa fica até a próxima recriação do Pod;
    - unidade presente mas parada (driver Docker; `docker stop` ou morta pelo daemon — com
      `unless-stopped` o Docker não a religa): o mesmo container é religado, sem recriar nem trocar
      a imagem, e os sidecars presentes são reiniciados depois dele, porque usam a rede dele; com o
      container rodando, só o sidecar parado é religado. A reconciliação não muda o estado do
      sistema ao religar: o monitor de saúde o devolve a ativo quando a app responde;
    - num portal de produção, sistema com agente tem a unidade removida e fica em erro;
    - unidade com o nome tomado por outra instalação: o sistema fica em erro e nada é tocado;
    - ao fim da passada, a saúde das conexões do catálogo é checada, uma vez por conexão.

    A reconciliação não disputa as operações do próprio portal: tenta a trava do sistema
    (`system_operation_lock`) sem esperar e pula o sistema ocupado nesta passada; com a trava,
    relê o sistema e pula se ele sumiu, foi arquivado ou está em provisionamento. Um erro
    inesperado num sistema (API do Docker ou do cluster fora do ar, por exemplo) vai para o log,
    não muda o estado dele e não interrompe a passada."""
    from .drivers import get_driver
    from .services.external_secrets import any_system_uses_apis

    driver = get_driver()
    if any_system_uses_apis():
        # antes de qualquer trava: um download demorado não pode segurar uma revogação
        driver.fetch_gateway_image()
    with session_scope() as s:
        system_ids = [sys.id for sys in s.execute(select(System)).scalars()]
    for system_id in system_ids:
        lock = system_operation_lock(system_id)
        if not lock.acquire(blocking=False):
            log.debug("reconciliação: sistema %s ocupado por outra operação; fica para a próxima", system_id)
            continue
        try:
            _reconcile_system(driver, system_id)
        except Exception:  # noqa: BLE001 - um sistema não derruba a passada (design D4)
            log.exception("reconciliação do sistema %s falhou", system_id)
        finally:
            lock.release()
    _check_connections_health()


def _reconcile_system(driver, system_id: str) -> None:
    """Reconcilia um sistema; chamada com a trava dele já segura."""
    from .drivers import ComputeUnitNotFound, ComputeUnitOwnedElsewhere
    from .services.systems import KIND_AGENT, get_system, is_production, set_status

    system = get_system(system_id)  # estado de agora, não o do início da passada
    if system is None or system.status in (SystemStatus.archived, SystemStatus.provisioning):
        return
    slug = system.slug
    if system.kind == KIND_AGENT and is_production():
        # portal de produção: um sistema com agente de antes da troca de papel não roda
        driver.remove(system)
        set_status(system_id, SystemStatus.error,
                   "este portal é de produção: sistemas com agente não são provisionados")
        return
    try:
        driver.reconcile_one(system_id, slug)
        publish_app_by_slug(slug)
    except ComputeUnitOwnedElsewhere as exc:
        # o nome está com outro dono (add-production-portal-install, D2): não toca nele
        log.warning("reconciliação de %s: %s", slug, exc)
        set_status(system_id, SystemStatus.error, str(exc))
    except ComputeUnitNotFound:
        log.warning("reconciliação: unidade de execução ausente para %s; recriando", slug)
        try:
            provision_system(system)  # recria sistema + sidecar juntos (task 5.4)
            publish_app_by_slug(slug)
        except Exception as exc:  # falha visível no estado do sistema
            set_status(system_id, SystemStatus.error, f"reconciliação falhou: {exc}")
        else:
            set_status(system_id, SystemStatus.active, "")  # design D5


def start_reconcile_loop(interval: float | None = None, stop: threading.Event | None = None) -> threading.Thread:
    """Inicia a reconciliação em segundo plano (change `portal-reconcile-loop`, design D1/D2): uma
    passada logo ao começar, depois uma a cada `interval` segundos (padrão
    `settings.reconcile_interval`). Com intervalo `<= 0`, só a primeira. Uma passada que falha vai
    para o log e não encerra o laço. Thread, não `nicegui.app.timer`: as chamadas ao Docker, ao
    cluster e aos bancos são bloqueantes e congelariam o event loop da UI.

    Pressupõe um processo do portal só (o chart e o compose sobem uma réplica): a trava por
    sistema é deste processo."""
    seconds = interval if interval is not None else get_settings().reconcile_interval
    stop = stop or threading.Event()

    def once() -> None:
        try:
            reconcile()
        except Exception:  # noqa: BLE001 - a próxima passada tenta de novo
            log.exception("passada de reconciliação falhou")

    def loop() -> None:
        once()
        if seconds <= 0:
            return
        while not stop.wait(seconds):
            once()

    thread = threading.Thread(target=loop, daemon=True, name="reconcile-loop")
    thread.start()
    return thread


def _check_connections_health() -> None:
    """Saúde das conexões do catálogo, uma vez por conexão e por passada (change
    add-db-manager-role, D11): uma conexão usada por vários sistemas é checada uma vez só, e uma
    ainda não autorizada também é checada, para quem gere o catálogo ver o estado antes."""
    from .services.connections import check_all_connections_health

    try:
        check_all_connections_health()
    except Exception:  # noqa: BLE001 - a saúde não derruba a passada
        log.exception("checagem de saúde das conexões falhou")


def publish_app_by_slug(slug: str) -> None:
    from .services.systems import get_system_by_slug

    system = get_system_by_slug(slug)
    if system is not None:
        publish_app(system)


@_holding_system_lock
def archive_system(system: System, actor: User) -> None:
    """Arquiva (só admin): para o container, preserva workspace, remove rota (spec container-lifecycle)."""
    require_configurator(actor, system)
    stop_and_remove(system)
    unpublish_app(system.slug)
    from .services.systems import set_status

    set_status(system.id, SystemStatus.archived, "")
    _telemetry_log.info(
        "sistema arquivado",
        extra={"system_id": system.id, "slug": system.slug, "actor_id": actor.id, "actor_email": actor.email},
    )


@_holding_system_lock
def delete_system(system: System, actor: User) -> None:
    """Exclusão definitiva (somente admin): container, workspace, repositório, config e as
    conversas do sistema. Decisões do gate, auditoria e uso de tokens ficam como histórico."""
    require_configurator(actor, system)
    _telemetry_log.info(
        "sistema excluído definitivamente",
        extra={"system_id": system.id, "slug": system.slug, "actor_id": actor.id, "actor_email": actor.email},
    )
    stop_and_remove(system)
    unpublish_app(system.slug)
    if get_settings().provisioning_driver == "kubernetes":
        # workspace real é a PVC, não `workspaces_dir` local (change
        # `fix-k8s-workspace-materialize-delete`) — só aqui, nunca em `stop_and_remove`/
        # `driver.remove()`, que preserva a PVC para arquivamento/reprovisionamento.
        from .drivers.kubernetes_driver import delete_workspace_pvc

        delete_workspace_pvc(system.slug)
    import shutil

    workspace = os.path.join(get_settings().workspaces_dir, system.slug)
    if os.path.isdir(workspace):
        shutil.rmtree(workspace, ignore_errors=True)
    # Repositório git do sistema, que vive fora do workspace (change
    # `isolate-workspace-repository`): diretório do portal no Docker, PVC próprio no Kubernetes.
    # Só aqui — arquivar preserva o repositório junto com o workspace.
    from .git_backend import get_backend

    get_backend().remove(system)
    # Vínculo com o repositório remoto (chave e token cifrados) e a cópia de retransmissão
    # (change `add-system-git-remote`). O repositório remoto em si não é tocado.
    from .services import git_remote

    git_remote.delete_for_system(system.id)
    from .services import admin_requests

    admin_requests.delete_for_system(system.id)
    # Conversas do sistema (sessões, execuções, eventos) e os checkpoints do repositório que acabou
    # de sair. Decisões do gate, auditoria e uso de tokens ficam (pentest A-17).
    from .services import system_purge

    removed = system_purge.purge_conversations(system.id)
    logging.getLogger(__name__).info("conversas do sistema %s apagadas: %s", system.slug, removed)
    shutil.rmtree(os.path.join(get_settings().git_relays_dir, system.slug), ignore_errors=True)
    # Config gerada pelo portal (config do agente + perfil de runtime). Nos dois drivers ela fica
    # no diretório local do portal — no Kubernetes o ConfigMap já sai com `stop_and_remove`, a
    # pasta não. Sem isto ela ficava órfã (change fix-delete-system-config). Só aqui: arquivar
    # preserva a pasta, e o reprovisionamento a reescreve.
    config_dir = os.path.join(get_settings().configs_dir, system.slug)
    if os.path.isdir(config_dir):
        shutil.rmtree(config_dir, ignore_errors=True)
