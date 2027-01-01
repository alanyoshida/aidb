"""Serviço de sistemas (spec system-management)."""

import logging
import re

from sqlalchemy import select

from .. import inference_token, telemetry
from ..agent_profiles import DEFAULT_PROFILE, get_profile
from ..db import session_scope
from ..edge import publish_app, unpublish_app
from ..models import AgentRun, ChatSession, DeploySettings, RunStatus, System, SystemCover, SystemStatus, User, utcnow
from ..provisioning import decide_execution_mode
from ..rbac import (
    NotPermitted,
    can_create_systems,
    configures_system,
    manages_system,
)
from ..security import generate_secret
from ..config import get_settings
from . import audit, images, litellm_sync, network_policy

log = logging.getLogger(__name__)
_telemetry_log = telemetry.get_logger()

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


class SlugTaken(Exception):
    pass


class InvalidSlug(Exception):
    pass


KIND_AGENT = "agent"
KIND_DEPLOY_ONLY = "deploy_only"
KINDS = (KIND_AGENT, KIND_DEPLOY_ONLY)


class AgentNotAllowedHere(Exception):
    """Portal de produção: sistemas com agente não são criados nem provisionados (D1)."""


def is_production() -> bool:
    return get_settings().installation_role == "production"


def resolve_kind(kind: str | None) -> str:
    """Tipo do sistema na criação: sem escolha, `deploy_only` num portal de produção e `agent`
    nos demais; `agent` num portal de produção é recusado."""
    if kind is None:
        return KIND_DEPLOY_ONLY if is_production() else KIND_AGENT
    if kind not in KINDS:
        raise ValueError(f"tipo de sistema desconhecido: {kind!r}")
    if kind == KIND_AGENT and is_production():
        raise AgentNotAllowedHere("este portal é de produção e só aceita sistemas só implantação")
    return kind


def _default_model(provider: str) -> str:
    """Modelo de um sistema criado sem escolher modelo: o padrão da plataforma se o provedor o
    oferece (ou não tem lista), senão o primeiro do catálogo do provedor. Antes, um sistema
    criado com OpenRouter ficava com glm-4.6, que não existe lá, e o agente não respondia."""
    from . import catalog

    default = get_settings().default_model
    entry = catalog.get_provider(provider) or {}
    models = entry.get("models") or []
    return default if not models or default in models else models[0]


def create_system(
    user: User,
    name: str,
    slug: str,
    provider: str | None = None,
    model: str | None = None,
    agent_profile: str | None = None,
    kind: str | None = None,
) -> System:
    """Cria o sistema; criador vira dono (spec: somente editor/admin).

    `agent_profile` é determinado agora, nunca mais re-resolvido depois
    (spec agent-runtime - "Perfil de runtime por sistema"); perfil
    desconhecido levanta `UnknownProfile` antes de qualquer gravação, em
    vez de persistir um perfil que `get_profile` não consegue resolver
    depois.

    Provedor e modelo de LLM são escolha de admin; sem eles vale o padrão do portal."""
    if not can_create_systems(user):
        raise NotPermitted("somente editores podem criar sistemas")
    if (provider or model) and not user.is_admin:
        raise NotPermitted("somente um administrador pode escolher o provedor de LLM")
    slug = slug.strip().lower()
    if not _SLUG_RE.match(slug):
        raise InvalidSlug("slug deve ser kebab-case: letras minúsculas, dígitos e hífen")
    agent_profile = agent_profile or DEFAULT_PROFILE
    get_profile(agent_profile)  # levanta UnknownProfile se o nome não existir
    settings = get_settings()
    kind = resolve_kind(kind)
    # Decidido aqui, não em provision_system: o modo de execução é fixado na
    # criação do sistema e fica imutável depois (spec container-lifecycle).
    # Pode levantar SandboxUnavailable (host sem Landlock, require_sandbox
    # ligado) — nesse caso o sistema não deve ser criado.
    execution_mode, sandbox_warning = decide_execution_mode()
    with session_scope() as s:
        exists = s.execute(select(System.id).where(System.slug == slug)).scalar_one_or_none()
        if exists is not None:
            raise SlugTaken(f"slug '{slug}' já existe")
        system = System(
            name=name.strip(),
            slug=slug,
            owner_id=user.id,
            provider=provider or settings.default_provider,
            model=model or _default_model(provider or settings.default_provider),
            status=SystemStatus.provisioning,
            status_message=sandbox_warning,
            execution_mode=execution_mode,
            identity_secret=generate_secret(),
            agent_profile=agent_profile,
            kind=kind,
        )
        s.add(system)
        s.flush()
        if kind == KIND_DEPLOY_ONLY:
            s.add(DeploySettings(system_id=system.id))
        s.expunge(system)
    audit.record(
        actor_id=user.id, actor_email=user.email, action="system.create", resource_type="system",
        resource_id=system.id, system_id=system.id,
        details={"name": system.name, "slug": system.slug, "tipo": system.kind},
    )
    # pré-popula a lista do modo restrito desde já (task 4.2) — pronta pra
    # quando o editor ligar o modo restrito, sem pip/npm quebrar na hora
    network_policy.seed_default_domains_if_empty(system.id)
    litellm_sync.sync_in_background()  # o modelo pode não estar na lista do provedor
    return system


def rename_system(system: System, name: str, actor: User) -> None:
    """Renomeia o sistema (nome de exibição); o slug permanece imutável."""
    if not manages_system(actor, system):
        raise NotPermitted("somente o dono ou um admin podem renomear o sistema")
    old = system.name
    new_name = name.strip()
    with session_scope() as s:
        row = s.get(System, system.id)
        assert row is not None
        row.name = new_name
    audit.record(
        actor_id=actor.id, actor_email=actor.email, action="system.rename", resource_type="system",
        resource_id=system.id, system_id=system.id, details={"old": old, "new": new_name},
    )


COVER_MAX_BYTES = 2 * 1024 * 1024


def set_system_cover(system: System, data: bytes, actor: User) -> None:
    """Grava (ou substitui) a capa do sistema; só dono ou admin (change capa-e-acoes-no-card-de-sistema).

    Levanta `images.ImageTooLarge`/`images.InvalidImage` para arquivo fora do limite/formato."""
    if not manages_system(actor, system):
        raise NotPermitted("somente o dono ou um admin podem alterar a capa do sistema")
    content_type = images.validate_image(data, COVER_MAX_BYTES)
    with session_scope() as s:
        row = s.get(SystemCover, system.id)
        if row is None:
            s.add(SystemCover(system_id=system.id, content_type=content_type, data=data))
        else:
            row.content_type = content_type
            row.data = data
            row.updated_at = utcnow()
    audit.record(
        actor_id=actor.id, actor_email=actor.email, action="system.cover.set", resource_type="system",
        resource_id=system.id, system_id=system.id, details={"content_type": content_type, "bytes": len(data)},
    )


def remove_system_cover(system: System, actor: User) -> None:
    if not manages_system(actor, system):
        raise NotPermitted("somente o dono ou um admin podem alterar a capa do sistema")
    with session_scope() as s:
        row = s.get(SystemCover, system.id)
        if row is not None:
            s.delete(row)
    audit.record(
        actor_id=actor.id, actor_email=actor.email, action="system.cover.remove", resource_type="system",
        resource_id=system.id, system_id=system.id,
    )


def get_system_cover(system_id: str) -> tuple[str, bytes] | None:
    """(tipo, bytes) da capa, ou None se o sistema não tem capa."""
    with session_scope() as s:
        row = s.get(SystemCover, system_id)
        return (row.content_type, row.data) if row is not None else None


def list_cover_versions(system_ids: list[str]) -> dict[str, int]:
    """`{system_id: versão}` dos sistemas que têm capa, sem carregar os bytes.

    A versão (timestamp da última troca) vai na URL da imagem para invalidar o cache."""
    if not system_ids:
        return {}
    with session_scope() as s:
        rows = s.execute(
            select(SystemCover.system_id, SystemCover.updated_at).where(SystemCover.system_id.in_(system_ids))
        ).all()
    return {sid: int(updated.timestamp() * 1000) for sid, updated in rows}


def get_system(system_id: str) -> System | None:
    with session_scope() as s:
        system = s.get(System, system_id)
        if system is not None:
            s.expunge(system)
        return system


def get_system_by_slug(slug: str) -> System | None:
    with session_scope() as s:
        system = s.execute(select(System).where(System.slug == slug)).scalar_one_or_none()
        if system is not None:
            s.expunge(system)
        return system


def inference_context(system_id: str) -> dict | None:
    """Contexto consultado pelo broker: versão do token, provedor/modelo e run/sessão ativos."""
    from . import catalog

    with session_scope() as s:
        system = s.get(System, system_id)
        if system is None:
            return None
        run = s.execute(
            select(AgentRun)
            .where(
                AgentRun.system_id == system_id,
                AgentRun.status.in_([RunStatus.running, RunStatus.awaiting_approval]),
            )
            .order_by(AgentRun.created_at.desc())
        ).scalars().first()
        session = s.get(ChatSession, run.chat_session_id) if run and run.chat_session_id else None
        provider_def = catalog.get_provider(system.provider)
        # Nome canônico do deployment no LiteLLM (mesma regra de litellm_sync).
        litellm_model = (
            f"{provider_def['provider_id'] or provider_def['id']}/{system.model}"
            if provider_def
            else system.model
        )
        return {
            "system_id": system.id,
            "version": system.inference_token_version,
            "provider": system.provider,
            "model": system.model,
            "litellm_model": litellm_model,
            "run_id": run.id if run else None,
            "chat_session_id": run.chat_session_id if run else None,
            "session_revoked": bool(session.inference_revoked) if session else False,
        }


def revoke_session_inference(chat_session_id: str, actor: User) -> None:
    """Marca a inferência de uma sessão como revogada (broker passa a recusar)."""
    with session_scope() as s:
        session = s.get(ChatSession, chat_session_id)
        if session is None:
            raise ValueError("sessão não encontrada")
        system = s.get(System, session.system_id)
        if system is None:
            raise ValueError("sistema da sessão não encontrado")
        if not configures_system(actor, system):
            raise NotPermitted("somente um administrador pode revogar a inferência da sessão")
        session.inference_revoked = True
    audit.record(
        actor_id=actor.id, actor_email=actor.email, action="chat_session.revoke_inference",
        resource_type="chat_session", resource_id=chat_session_id, system_id=system.id, details={},
    )


def set_status(system_id: str, status: SystemStatus, message: str = "") -> None:
    with session_scope() as s:
        system = s.get(System, system_id)
        assert system is not None
        system.status = status
        system.status_message = message
    _telemetry_log.info(
        "status do sistema alterado",
        extra={"system_id": system_id, "status": status.value, "status_message": message},
    )


def set_provider(system_id: str, provider: str, model: str, actor: User) -> None:
    if not provider or not (model or "").strip():
        raise ValueError("provedor e modelo são obrigatórios")
    with session_scope() as s:
        system = s.get(System, system_id)
        assert system is not None
        if not configures_system(actor, system):
            raise NotPermitted("somente um administrador pode alterar o provedor do sistema")
        system.provider = provider
        system.model = model.strip()
    audit.record(
        actor_id=actor.id, actor_email=actor.email,
        action="system.provider", resource_type="system",
        resource_id=system_id, system_id=system_id, details={"provider": provider, "model": model.strip()},
    )
    litellm_sync.sync_in_background()
    _reprovision_async(system_id)


def _reprovision_async(system_id: str) -> None:
    """Aplica provedor/modelo ao container (o opencode.json é fixado na criação)."""
    import threading

    def work() -> None:
        try:
            from ..provisioning import provision_system, publish_app

            fresh = get_system(system_id)
            if fresh is not None:
                provision_system(fresh)
                publish_app(fresh)
                set_status(system_id, SystemStatus.active, "")
        except Exception as exc:
            # sem isto a troca só aparecia no log: a página mostrava o provedor novo e o
            # container seguia com o antigo
            log.exception("não foi possível aplicar o provedor ao sistema %s", system_id)
            set_status(system_id, SystemStatus.error, f"não foi possível aplicar o provedor: {exc}")

    threading.Thread(target=work, daemon=True, name=f"refresh-provider-{system_id}").start()


def revoke_inference_access(system_id: str, actor: User) -> str:
    """Revoga o token opaco de inferência do sistema (incrementa a versão).

    Apenas admin. A recriação do container aplica o novo token
    (a env de credencial é fixada na criação).
    """
    with session_scope() as s:
        system = s.get(System, system_id)
        if system is None:
            raise ValueError(f"sistema {system_id} não encontrado")
        if not configures_system(actor, system):
            raise NotPermitted("somente um administrador pode revogar o acesso de inferência")
    new_version, token = inference_token.rotate(system_id)
    audit.record(
        actor_id=actor.id, actor_email=actor.email, action="system.revoke_inference",
        resource_type="system", resource_id=system_id, system_id=system_id,
        details={"inference_version": new_version},
    )
    _reprovision_async(system_id)
    return token


def set_container(system_id: str, container_id: str) -> None:
    with session_scope() as s:
        system = s.get(System, system_id)
        assert system is not None
        system.container_id = container_id


def advertise_app(system: System) -> None:
    """Publica a rota da app no edge (chamado quando a app fica sadia)."""
    publish_app(system)


def unadvertise_app(slug: str) -> None:
    unpublish_app(slug)
