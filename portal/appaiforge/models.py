"""Modelo de dados do portal (ADR 0007; change appai-forge-mvp task 1.3)."""

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    JSON,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return uuid.uuid4().hex


class UserType(str, enum.Enum):
    admin = "admin"
    editor = "editor"
    app_user = "app_user"


class SystemStatus(str, enum.Enum):
    provisioning = "provisioning"
    active = "active"
    error = "error"
    archived = "archived"


class ExecutionMode(str, enum.Enum):
    """Modo de execução do container do sistema (ADR 0018, spec container-lifecycle).

    Fixado na criação do sistema e imutável depois: `legacy` é o comportamento
    anterior à etapa 1 (container roda como root); `reduced` é a identidade de
    execução reduzida da etapa 1 (não-root, sem capabilities), sem o
    confinamento por seccomp/Landlock; `sandboxed` é `reduced` mais o
    confinamento da etapa 2 (capability `agent-sandbox`) — syscalls e
    caminhos filtrados pelo próprio supervisor antes de executar o agente.
    Sistemas criados antes da etapa 1 ficam em `legacy` sem migração de dono
    do workspace; sistemas novos nascem em `sandboxed` quando o host suporta
    Landlock, ou em `reduced` quando não suporta e `require_sandbox` está
    desligado (`provisioning.decide_execution_mode`).
    """

    legacy = "legacy"
    reduced = "reduced"
    sandboxed = "sandboxed"


class RunStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    awaiting_approval = "awaiting_approval"
    succeeded = "succeeded"
    interrupted = "interrupted"
    failed = "failed"


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    # Nulo para usuários-sombra do modo oidc (sem credencial local; change add-oidc-sso).
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    type: Mapped[UserType] = mapped_column(Enum(UserType, name="user_type"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    theme: Mapped[str] = mapped_column(String(32), default="light-indigo", server_default="light-indigo")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # `sub` do IdP (modo oidc): chave estável do usuário-sombra; e-mail e tipo são
    # atualizados a cada login a partir do token.
    idp_subject: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    # Admin de emergência definido por ENV; não é gerenciável pela UI.
    break_glass: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Capacidade de DB Manager (change add-db-manager-role, D1): soma-se ao tipo global e
    # permite gerir o catálogo de conexões e as autorizações por sistema. No modo oidc é
    # atualizada a cada login a partir do papel `db_manager` do token.
    db_manager: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def is_admin(self) -> bool:
        return self.type == UserType.admin

    @property
    def is_editor(self) -> bool:
        return self.type == UserType.editor

    @property
    def is_db_manager(self) -> bool:
        return bool(self.db_manager)


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # Último uso, regravado no máximo a cada poucos minutos: base do limite de inatividade.
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Rotação do token do cookie: hash do token atual (nulo = nunca trocou, e o hash é o próprio `id`,
    # que não muda porque as telas abertas o guardam) e do anterior, aceito por algumas horas.
    token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    previous_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Como a sessão foi aberta: "local", "oidc" ou "break_glass" (change add-oidc-sso).
    auth_method: Mapped[str] = mapped_column(String(20), default="local", server_default="local")
    # Snapshot da identidade vinda do token (modo oidc): tipo global e nomes de grupos.
    user_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    groups: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Snapshot da capacidade de DB Manager vinda do token (modo oidc; nulo no modo local).
    db_manager: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    # Tokens do IdP cifrados (Fernet): refresh para revalidar, id_token para o logout.
    refresh_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    id_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Próxima revalidação junto ao IdP (nulo = sessão local, sem revalidação).
    revalidate_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PortalInstance(Base):
    """Linha única com o modo de autenticação gravado no primeiro boot (change add-oidc-sso,
    requirement "Modo de autenticação fixado na instalação")."""

    __tablename__ = "portal_instance"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    auth_mode: Mapped[str] = mapped_column(String(20))
    # Identidade da instalação (change add-production-portal-install, D1): rótulo dos
    # containers que este portal cria; vazia só numa base anterior, até o próximo boot.
    installation_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ObservedIdpGroup(Base):
    """Nomes de grupo vistos em tokens do IdP (modo oidc) — alimentam as sugestões ao
    cadastrar grupos; não concedem acesso por si."""

    __tablename__ = "observed_idp_groups"

    name: Mapped[str] = mapped_column(String(255), primary_key=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GroupMember(Base):
    __tablename__ = "group_members"

    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)


class System(Base):
    __tablename__ = "systems"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(63), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    provider: Mapped[str] = mapped_column(String(40), default="glm")
    model: Mapped[str] = mapped_column(String(120), default="glm-4.6")
    status: Mapped[SystemStatus] = mapped_column(Enum(SystemStatus, name="system_status"), default=SystemStatus.provisioning)
    status_message: Mapped[str] = mapped_column(Text, default="")
    container_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    execution_mode: Mapped[ExecutionMode] = mapped_column(
        Enum(ExecutionMode, name="execution_mode"), default=ExecutionMode.reduced
    )
    identity_secret: Mapped[str] = mapped_column(String(64))
    # Token de serviço da API do agente deste sistema (change authenticate-agent-harness-api, D1):
    # cifrado, gerado na primeira leitura por `harness_auth.harness_token`. O portal o envia em
    # toda chamada ao harness; o container recebe só o SHA-256 dele, com que o supervisor confere.
    harness_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Tipo do sistema (change add-deploy-only-system, D1): `agent` (com agente e chat) ou
    # `deploy_only` (só implanta versões aprovadas de um repositório). Fixado na criação.
    kind: Mapped[str] = mapped_column(String(20), default="agent", server_default="agent")
    # Perfil de runtime do agente (capability agent-runtime, change
    # generalize-agent-runtime-plumbing). Determinado no provisionamento,
    # nunca re-resolvido depois; string livre (não Enum) porque o conjunto
    # de perfis é extensível (agent_profiles.PROFILES).
    agent_profile: Mapped[str] = mapped_column(String(60), default="opencode", server_default="opencode")
    # Versão do token opaco de inferência (etapa 3, ADR 0020). Revogar o acesso
    # de um sistema = incrementar esta versão; o token antigo deixa de validar.
    inference_token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Versão da chave do gateway de saída (change gateway-credencial-sob-demanda). Sobe a cada
    # criação do sidecar; a chave anterior deixa de abrir pedidos.
    api_gateway_key_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Controles do proxy HTTP(S) de saída (change agent-https-forward-proxy,
    # D6/D7): desligar internet_enabled esvazia a allow-list do proxy por
    # completo (o broker, quando habilitado, não passa por este proxy, então
    # não é afetado); ligar restricted_network substitui a allow-list padrão
    # pela lista de AllowedDomain cadastrada, em vez de somar a ela.
    internet_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    restricted_network: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PortalBranding(Base):
    """Marca do portal: nome e logo (change logo-e-nome-do-portal, D1). Linha única (`id=1`); sem linha
    vale o padrão ("AIDB", sem logo). `logo_data` é deferred: a barra lê nome e versão a cada página
    e os bytes só saem pela rota do logo."""

    __tablename__ = "portal_branding"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    brand_name: Mapped[str] = mapped_column(String(40), default="AIDB")
    logo_content_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    logo_data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    logo_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ExternalSecret(Base):
    """Segredo externo do catálogo (change gateway-de-segredos-externos, D1): credencial de uma API de
    terceiros que a app usa pelo gateway de saída. O valor só sai cifrado do portal para o sidecar."""

    __tablename__ = "external_secrets"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    base_url: Mapped[str] = mapped_column(String(500))
    header_name: Mapped[str] = mapped_column(String(100))
    header_prefix: Mapped[str] = mapped_column(String(40), default="", server_default="")
    value_encrypted: Mapped[str] = mapped_column(Text)
    value_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ExternalSecretGrant(Base):
    """Autorização de um segredo para um sistema (D1). `max_rpm` e `alias` são do admin; `active`,
    do dono. `alias_key` é o alias normalizado para `EXTERNAL_API_<...>`."""

    __tablename__ = "external_secret_grants"
    __table_args__ = (
        UniqueConstraint("secret_id", "system_id", name="uq_ext_grant_secret_system"),
        Index(
            "uq_ext_grant_active_alias", "system_id", "alias_key", unique=True,
            postgresql_where=text("active"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    secret_id: Mapped[str] = mapped_column(ForeignKey("external_secrets.id"), index=True)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    max_rpm: Mapped[int] = mapped_column(Integer, default=60)
    active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    alias: Mapped[str | None] = mapped_column(String(120), nullable=True)
    alias_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    granted_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExternalSecretNotice(Base):
    """Aviso ao dono sobre uma ação do admin que mudou o que o sistema alcança (D1). Guarda nome e
    alias como texto: a autorização e o segredo podem não existir mais."""

    __tablename__ = "external_secret_notices"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    secret_name: Mapped[str] = mapped_column(String(120))
    alias: Mapped[str | None] = mapped_column(String(120), nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ExternalApiCall(Base):
    """Registro de uma chamada feita pelo gateway (D9): sem corpo, sem cabeçalhos, sem o valor.
    `system_id` sem chave estrangeira: o registro chega do sidecar e não pode falhar por isso."""

    __tablename__ = "external_api_calls"
    __table_args__ = (Index("ix_ext_calls_system_created", "system_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(String(32))
    alias: Mapped[str] = mapped_column(String(120))
    secret_name: Mapped[str] = mapped_column(String(120), default="")
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(300))
    status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outcome: Mapped[str] = mapped_column(String(30))
    request_bytes: Mapped[int] = mapped_column(Integer, default=0)
    response_bytes: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SystemCover(Base):
    """Imagem de capa do sistema (change capa-e-acoes-no-card-de-sistema, D1).

    Tabela própria para que `select(System)` nunca carregue os bytes da imagem."""

    __tablename__ = "system_covers"

    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), primary_key=True)
    content_type: Mapped[str] = mapped_column(String(40))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class SystemGroup(Base):
    __tablename__ = "system_groups"

    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), primary_key=True)
    group_id: Mapped[str] = mapped_column(ForeignKey("groups.id"), primary_key=True)


# Modos de acesso de uma conexão num sistema, em ordem crescente (change add-db-manager-role, D5).
ACCESS_MODES = ("read_only", "read_write", "schema_admin")


class DbConnection(Base):
    """Conexão do catálogo de bancos (change add-db-manager-role, D3): não pertence a nenhum
    sistema; chega a um sistema por uma `DbConnectionGrant` ativa."""

    __tablename__ = "db_connections"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    kind: Mapped[str] = mapped_column(String(20), default="postgres")
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer, default=5432)
    database: Mapped[str] = mapped_column(String(255))
    username: Mapped[str] = mapped_column(String(255))
    password_encrypted: Mapped[str] = mapped_column(Text)
    # TLS entre o proxy e o banco (Postgres e MySQL): "disable", "require" ou "verify-full"; a CA
    # em PEM vale só no último (vazia: CAs públicas do sistema).
    tls_mode: Mapped[str] = mapped_column(String(20), default="disable", server_default="disable")
    tls_ca: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="unknown")
    status_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DbConnectionGrant(Base):
    """Autorização de uma conexão do catálogo para um sistema (D3).

    `alias` e `mode` são de quem gere o catálogo; `active`, do dono do sistema. O alias vira
    `DATABASE_URL_<ALIAS>` e o nome da ferramenta do agente; `alias_key` é o alias normalizado para
    a variável de ambiente. `max_mode` é o antigo teto (ADR 0038): sempre igual a `mode`, mantido
    para que a versão anterior do portal continue lendo a tabela."""

    __tablename__ = "db_connection_grants"
    __table_args__ = (
        UniqueConstraint("connection_id", "system_id", name="uq_grant_connection_system"),
        Index(
            "uq_grant_active_alias", "system_id", "alias_key", unique=True,
            postgresql_where=text("active"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    connection_id: Mapped[str] = mapped_column(ForeignKey("db_connections.id"), index=True)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    max_mode: Mapped[str] = mapped_column(String(20), default="read_write")
    active: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    alias: Mapped[str | None] = mapped_column(String(120), nullable=True)
    alias_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    mode: Mapped[str] = mapped_column(String(20), default="read_write")
    schema_admin_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    granted_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SystemConnectionNotice(Base):
    """Aviso ao dono do sistema sobre uma ação de quem gere o catálogo que mudou o que o
    sistema recebe (D9). Guarda nome e alias como texto: a autorização e a conexão podem
    não existir mais."""

    __tablename__ = "system_connection_notices"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    connection_name: Mapped[str] = mapped_column(String(120))
    alias: Mapped[str | None] = mapped_column(String(120), nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AllowedDomain(Base):
    """Domínio liberado no modo restrito do proxy HTTP(S) de saída (change
    `agent-https-forward-proxy`, D7) — só usado quando `System.restricted_network`
    está ligado; nasce pré-populada com os registros de pacote mais usados
    (task 4.2), editável pelo editor do sistema a partir daí."""

    __tablename__ = "allowed_domains"
    __table_args__ = (UniqueConstraint("system_id", "domain", name="uq_allowed_domain_per_system"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    domain: Mapped[str] = mapped_column(String(255))
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    harness_session_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    title: Mapped[str | None] = mapped_column(String(100), nullable=True)
    context_reset: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # Revogação seletiva da inferência desta sessão (etapa 3, ADR 0020).
    inference_revoked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    user_email: Mapped[str] = mapped_column(String(255), default="")
    chat_session_id: Mapped[str | None] = mapped_column(ForeignKey("chat_sessions.id"), nullable=True)
    status: Mapped[RunStatus] = mapped_column(Enum(RunStatus, name="run_status"), default=RunStatus.queued)
    prompt: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Checkpoint(Base):
    __tablename__ = "checkpoints"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True)
    git_sha: Mapped[str] = mapped_column(String(40))
    message: Mapped[str] = mapped_column(Text)
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    author_email: Mapped[str] = mapped_column(String(255), default="")
    # De onde veio o checkpoint (change isolate-workspace-repository): `run`, `manual` ou
    # `restore`. Texto livre — a change add-system-git-remote acrescenta `remote`.
    origin: Mapped[str] = mapped_column(String(20), default="run", server_default="run")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SystemGitRemote(Base):
    """Vínculo de um sistema com um repositório git remoto (change add-system-git-remote, D2).

    A chave privada de implantação e o token de API ficam cifrados e nunca saem do portal: o
    envio e a promoção partem do processo do portal, nunca do container do sistema."""

    __tablename__ = "system_git_remotes"

    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), primary_key=True)
    url: Mapped[str] = mapped_column(String(500), default="", server_default="")
    working_branch: Mapped[str] = mapped_column(String(200), default="homolog", server_default="homolog")
    target_branch: Mapped[str] = mapped_column(String(200), default="main", server_default="main")
    public_key: Mapped[str] = mapped_column(Text)
    private_key_encrypted: Mapped[str] = mapped_column(Text)
    # Chave do servidor confirmada por quem gerencia o sistema (linha de known_hosts sem o host).
    host_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Vazio = derivado do host do endereço SSH (https://<host>).
    api_url: Mapped[str] = mapped_column(String(500), default="", server_default="")
    api_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # synced | pending | diverged | error
    state: Mapped[str] = mapped_column(String(20), default="synced", server_default="synced")
    state_detail: Mapped[str] = mapped_column(Text, default="", server_default="")
    last_pushed_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    conflict_files: Mapped[list | None] = mapped_column(JSON, nullable=True)
    merge_in_progress: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    unsaved_blocked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    last_mr_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    mr_iid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mr_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    mr_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mr_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mr_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AdminRequest(Base):
    """Pedido do dono de uma app ao administrador (change permissoes-e-conversa-em-foco, D7).

    Aberto enquanto `closed_at` é nulo, no máximo um por app e motivo. `dismissed` separa o pedido
    que um admin dispensou do que se encerrou porque o motivo acabou."""

    __tablename__ = "admin_requests"
    __table_args__ = (
        Index(
            "uq_admin_request_open", "system_id", "reason", unique=True,
            postgresql_where=text("closed_at IS NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    reason: Mapped[str] = mapped_column(String(30))
    author_email: Mapped[str] = mapped_column(String(255), default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class DeploySettings(Base):
    """Configuração de implantação de um sistema só implantação (design D3)."""

    __tablename__ = "deploy_settings"

    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), primary_key=True)
    tag_pattern: Mapped[str] = mapped_column(String(100), default="v*", server_default="v*")
    mode: Mapped[str] = mapped_column(String(20), default="manual", server_default="manual")  # manual | automatic
    detection: Mapped[str] = mapped_column(String(20), default="polling", server_default="polling")  # polling | webhook
    webhook_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Deployment(Base):
    """Uma implantação de versão num sistema só implantação (design D3)."""

    __tablename__ = "deployments"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    tag: Mapped[str] = mapped_column(String(200))
    commit_sha: Mapped[str] = mapped_column(String(64), default="", server_default="")
    trigger: Mapped[str] = mapped_column(String(20))  # manual | polling | webhook
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(20))  # running | succeeded | failed | rolled_back
    detail: Mapped[str] = mapped_column(Text, default="", server_default="")
    previous_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TokenUsage(Base):
    __tablename__ = "token_usage"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    # nulo depois que o sistema é excluído: o custo fica, a execução não (pentest A-17)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True, index=True)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    user_email: Mapped[str] = mapped_column(String(255), default="")
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(120))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[float] = mapped_column(Float, default=0.0)
    # Id do evento no LiteLLM: garante idempotência do callback de uso.
    external_id: Mapped[str | None] = mapped_column(String(120), nullable=True, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Guideline(Base):
    __tablename__ = "guidelines"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    version: Mapped[int] = mapped_column(Integer, default=1)
    content: Mapped[str] = mapped_column(Text)
    updated_by_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_by_email: Mapped[str] = mapped_column(String(255), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProviderKey(Base):
    __tablename__ = "provider_keys"

    provider: Mapped[str] = mapped_column(String(40), primary_key=True)
    key_encrypted: Mapped[str] = mapped_column(String(500))


class LlmProvider(Base):
    """Catálogo de provedores de LLM (capability llm-provider-catalog)."""

    __tablename__ = "llm_provider"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    label: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(30), default="openai-compatible")  # native | openai-compatible
    provider_id: Mapped[str] = mapped_column(String(60))
    base_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    env_name: Mapped[str] = mapped_column(String(60), default="")
    models: Mapped[list] = mapped_column(JSON, default=list)
    is_preset: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GateDecision(Base):
    __tablename__ = "gate_decisions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True, index=True)
    origin: Mapped[str] = mapped_column(String(10))  # agente | app
    sql: Mapped[str] = mapped_column(Text)
    connection_name: Mapped[str] = mapped_column(String(120), default="")
    classification: Mapped[str] = mapped_column(String(12))  # normal | confirmavel | bloqueada
    decision: Mapped[str] = mapped_column(String(10))  # aprovada | recusada | bloqueada | sombra | liberada
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    author_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class GateRequest(Base):
    """Pedido de aprovação de statement confirmável vindo do proxy de banco
    (sidecar, change db-proxy-gate-data-plane) — segura a conexão até o
    editor decidir, recusar ou o prazo expirar. Decidido, também gera um
    `GateDecision` (auditoria), igual ao caminho do agente."""

    __tablename__ = "gate_requests"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    system_id: Mapped[str] = mapped_column(ForeignKey("systems.id"), index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id"), nullable=True, index=True)
    origin: Mapped[str] = mapped_column(String(10))  # agente | app
    sql: Mapped[str] = mapped_column(Text)
    connection_name: Mapped[str] = mapped_column(String(120), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(10), index=True)  # pendente | aprovada | recusada | expirada
    author_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    author_email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RunEventRecord(Base):
    __tablename__ = "run_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSON, default={})
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentTelemetrySpan(Base):
    """Span de telemetria persistido para o Debug log do chat (capability
    agent-telemetry, change agent-telemetry-backend-agnostic) — gravado por
    um SpanProcessor próprio, em paralelo à exportação OTLP para o Collector;
    não depende de nenhum backend de observabilidade externo para ser lido."""

    __tablename__ = "agent_telemetry_spans"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id"), index=True)
    span_id: Mapped[str] = mapped_column(String(32))
    parent_span_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    name: Mapped[str] = mapped_column(String(80))
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    attributes: Mapped[dict] = mapped_column(JSON, default={})


class ManagementAudit(Base):
    """Trilha de auditoria das ações de escrita da gestão (capability management-audit)."""

    __tablename__ = "management_audit"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    actor_email: Mapped[str] = mapped_column(String(255), default="")
    action: Mapped[str] = mapped_column(String(60), index=True)
    resource_type: Mapped[str] = mapped_column(String(40), index=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    system_id: Mapped[str | None] = mapped_column(ForeignKey("systems.id"), nullable=True, index=True)
    details: Mapped[dict] = mapped_column(JSON, default={})
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
