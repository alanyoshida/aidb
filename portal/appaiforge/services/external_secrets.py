"""Segredos externos e gateway de saída (change gateway-de-segredos-externos).

- Catálogo (D1, spec external-secrets): só admin cria, edita, troca o valor e exclui. O valor é
  cifrado (Fernet) e nunca devolvido por nenhuma função deste módulo. Ao gateway que o pede numa
  rota selada, quem entrega o valor é `gateway_delivery.credential_for`.
- Autorização por sistema (spec external-secret-access): o admin autoriza com um limite de
  chamadas por minuto e um alias, que vira `EXTERNAL_API_<ALIAS>` na app; o dono liga e desliga.
- Ativação só em sistema que isola o agente do gateway (D3) e num driver que oferece o gateway (D13).
- Registro das chamadas (D9) e contexto para o agente (D12).
"""

from __future__ import annotations

import ipaddress
import logging
import re
import threading
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import delete, select

from ..auth import current_identity
from ..config import get_settings
from ..db import session_scope
from ..internal_destinations import (
    DEFAULT_PORTS,
    is_metadata_or_local,
    is_metadata_or_local_name,
    is_plain_host,
    is_private,
    match,
)
from ..models import (
    ExecutionMode,
    ExternalApiCall,
    ExternalSecret,
    ExternalSecretGrant,
    ExternalSecretNotice,
    System,
    SystemStatus,
    User,
    utcnow,
)
from ..rbac import manages_system
from ..security import encrypt_secret
from . import audit
from .systems import NotPermitted

log = logging.getLogger(__name__)

# Porta de loopback do gateway (D3): fora da faixa do gate de banco (15400+) e do proxy de saída
# (15500). Não entra nas portas liberadas ao agente; só a app a alcança.
API_GATEWAY_PORT = 15600
ENV_PREFIX = "EXTERNAL_API_"

_NAME_MAX = 120
_VALUE_MAX = 8192
_PREFIX_MAX = 40
_ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,119}$")
# token de cabeçalho HTTP (RFC 9110)
_HEADER_RE = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,100}$")
# cabeçalhos que o gateway controla e não podem ser o de autenticação
_FORBIDDEN_HEADERS = {
    "host", "content-length", "transfer-encoding", "connection", "keep-alive", "upgrade", "te",
    "trailer", "proxy-authorization", "proxy-connection", "accept-encoding",
}


class InvalidSecret(ValueError):
    """Dado do segredo inválido (nome, destino, cabeçalho, valor)."""


class SecretNotFound(Exception):
    pass


class SecretExists(Exception):
    pass


class GrantExists(Exception):
    pass


class InvalidLimit(ValueError):
    pass


class InvalidAlias(ValueError):
    pass


class AliasTaken(Exception):
    pass


class NotIsolated(Exception):
    """O sistema não isola o agente do gateway (não está em `sandboxed` nem é só implantação)."""


class GatewayUnsupported(Exception):
    """O driver de provisionamento ativo não oferece o gateway."""


# --- validação ---------------------------------------------------------------------------------

def _host_is_blocked(host: str, allow_private: bool) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        name = host.lower().rstrip(".")
        if is_metadata_or_local_name(name) or name.endswith(".internal"):
            return True
        # nome sem domínio é serviço da rede interna (postgres, portal...): só com allow_private
        return "." not in name and not allow_private
    return is_metadata_or_local(ip) or (not allow_private and is_private(ip))


def validate_base_url(url: str, *, allow_private: bool | None = None) -> str:
    """Destino aceito: `https://host[:porta][/prefixo]`, sem credencial, query ou fragmento, e sem
    apontar para a máquina local, rede privada ou metadados de nuvem. Um destino interno declarado
    na instalação pode ser `http` ou de rede privada. Devolve sem barra final."""
    if allow_private is None:
        allow_private = get_settings().api_gateway_allow_private_destinations
    raw = (url or "").strip()
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        raise InvalidSecret("destino inválido") from None
    internal = match(raw) is not None
    if parts.scheme != "https" and not internal:
        raise InvalidSecret("o destino precisa ser HTTPS (https://...)")
    if parts.username or parts.password or "@" in parts.netloc:
        raise InvalidSecret("o destino não pode ter usuário ou senha no endereço")
    if parts.query or parts.fragment:
        raise InvalidSecret("o destino não pode ter query string nem fragmento")
    host = parts.hostname or ""
    if not host:
        raise InvalidSecret("o destino precisa ter um host")
    if not is_plain_host(host):
        raise InvalidSecret("host do destino inválido: use um nome sem acentos ou um endereço IP completo")
    if port is not None and not 1 <= port <= 65535:
        raise InvalidSecret("porta do destino inválida")
    if any(seg in ("..", ".") for seg in parts.path.split("/")) or "\\" in parts.path:
        raise InvalidSecret("caminho do destino inválido")
    # a lista de destinos internos já recusa loopback e metadados
    if not internal and _host_is_blocked(host, allow_private):
        raise InvalidSecret("destinos locais e de rede privada não são aceitos")
    netloc = f"[{host}]" if ":" in host else host
    if port is not None and port != DEFAULT_PORTS[parts.scheme]:
        netloc += f":{port}"
    path = parts.path.rstrip("/")
    return f"{parts.scheme}://{netloc}{path}"


def validate_header_name(name: str) -> str:
    clean = (name or "").strip()
    if not _HEADER_RE.match(clean):
        raise InvalidSecret("nome de cabeçalho HTTP inválido")
    if clean.lower() in _FORBIDDEN_HEADERS:
        raise InvalidSecret(f"o cabeçalho {clean} é controlado pelo gateway e não pode ser usado")
    return clean


def _validate_prefix(prefix: str | None) -> str:
    value = prefix or ""
    if len(value) > _PREFIX_MAX or "\r" in value or "\n" in value:
        raise InvalidSecret(f"o prefixo tem no máximo {_PREFIX_MAX} caracteres, numa linha só")
    return value


def _validate_value(value: str) -> str:
    if not value or not value.strip():
        raise InvalidSecret("informe o valor do segredo")
    if len(value) > _VALUE_MAX or "\r" in value or "\n" in value:
        raise InvalidSecret("o valor tem no máximo 8192 caracteres, numa linha só")
    return value


def _validate_name(name: str) -> str:
    clean = (name or "").strip()
    if not clean or len(clean) > _NAME_MAX:
        raise InvalidSecret(f"informe o nome do segredo (até {_NAME_MAX} caracteres)")
    return clean


def env_key(alias: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", alias.upper())


def env_name(alias_key: str) -> str:
    return f"{ENV_PREFIX}{alias_key}"


def gateway_url(alias_key: str) -> str:
    return f"http://127.0.0.1:{API_GATEWAY_PORT}/{alias_key.lower()}"


# --- permissões e auditoria --------------------------------------------------------------------

def _require_admin(actor: User | None) -> None:
    if actor is not None and not actor.is_admin:
        raise NotPermitted("operação restrita a administradores")


def _require_granter(actor: User | None) -> None:
    """Autorizar mexe no que um sistema alcança: sem saber quem pede, é recusado."""
    current = current_identity(actor)
    if current is None or not current.is_admin:
        raise NotPermitted("operação restrita a administradores")


def _require_system_manager(actor: User | None, system: System) -> None:
    if not manages_system(actor, system):
        raise NotPermitted("permissão insuficiente para gerenciar as APIs externas deste sistema")


def _audit(actor: User | None, action: str, resource_id: str | None, details: dict,
           system_id: str | None = None) -> None:
    # chaves sem "secret", "key", "chave", "token": o saneador da auditoria as descartaria (D10)
    audit.record(
        actor_id=actor.id if actor else None, actor_email=actor.email if actor else None,
        action=action, resource_type="external_secret", resource_id=resource_id, system_id=system_id,
        details=details,
    )


def _notice(s, system_id: str, kind: str, secret_name: str, alias: str | None, detail: str,
            actor: User | None) -> None:
    s.add(ExternalSecretNotice(
        system_id=system_id, kind=kind, secret_name=secret_name, alias=alias, detail=detail,
        actor_email=actor.email if actor else None,
    ))


# --- catálogo (admin) --------------------------------------------------------------------------

def _admin_view(secret: ExternalSecret, grants: list[tuple[ExternalSecretGrant, System]],
                repeated: set[str]) -> dict:
    return {
        "id": secret.id,
        "name": secret.name,
        "description": secret.description or "",
        "base_url": secret.base_url,
        "header_name": secret.header_name,
        "header_prefix": secret.header_prefix or "",
        "value_updated_at": secret.value_updated_at.isoformat(),
        "grants": [
            {"grant_id": g.id, "system_id": sys_.id, "slug": sys_.slug, "system_name": sys_.name,
             "max_rpm": g.max_rpm, "active": g.active, "alias": g.alias, "repeated_alias": g.id in repeated}
            for g, sys_ in grants
        ],
    }


def list_secrets(actor: User | None = None) -> list[dict]:
    _require_admin(actor)
    with session_scope() as s:
        secrets = s.execute(select(ExternalSecret).order_by(ExternalSecret.name)).scalars().all()
        rows = s.execute(
            select(ExternalSecretGrant, System)
            .join(System, System.id == ExternalSecretGrant.system_id)
            .order_by(System.slug)
        ).all()
        by_secret: dict[str, list] = {}
        for g, sys_ in rows:
            by_secret.setdefault(g.secret_id, []).append((g, sys_))
        counts = Counter((g.system_id, g.alias_key) for g, _ in rows)
        repeated = {g.id for g, _ in rows if g.alias_key and counts[(g.system_id, g.alias_key)] > 1}
        return [_admin_view(sec, by_secret.get(sec.id, []), repeated) for sec in secrets]


def create_secret(
    name: str, base_url: str, header_name: str, value: str, *, header_prefix: str = "",
    description: str | None = None, actor: User | None = None,
) -> dict:
    _require_admin(actor)
    clean_name = _validate_name(name)
    url = validate_base_url(base_url)
    header = validate_header_name(header_name)
    prefix = _validate_prefix(header_prefix)
    raw = _validate_value(value)
    with session_scope() as s:
        if s.execute(select(ExternalSecret.id).where(ExternalSecret.name == clean_name)).first():
            raise SecretExists(f"já existe um segredo chamado {clean_name}")
        secret = ExternalSecret(
            name=clean_name, base_url=url, header_name=header, header_prefix=prefix,
            value_encrypted=encrypt_secret(raw), description=(description or "").strip() or None,
        )
        s.add(secret)
        s.flush()
        secret_id = secret.id
    _audit(actor, "external_secret.create", secret_id, {"nome": clean_name, "destino": url})
    return {"id": secret_id}


def update_secret(
    secret_id: str, *, name: str, base_url: str, header_name: str, header_prefix: str = "",
    description: str | None = None, value: str | None = None, actor: User | None = None,
) -> None:
    """Edita o segredo; `value` vazio ou None mantém o valor guardado. Mudanças que afetam a
    chamada (destino, cabeçalho, prefixo, valor) chegam aos sistemas que o usam sem ação do dono."""
    _require_admin(actor)
    clean_name = _validate_name(name)
    url = validate_base_url(base_url)
    header = validate_header_name(header_name)
    prefix = _validate_prefix(header_prefix)
    rotate = bool(value and value.strip())
    raw = _validate_value(value) if rotate else None
    with session_scope() as s:
        secret = s.get(ExternalSecret, secret_id)
        if secret is None:
            raise SecretNotFound("segredo não encontrado")
        clash = s.execute(
            select(ExternalSecret.id).where(ExternalSecret.name == clean_name, ExternalSecret.id != secret_id)
        ).first()
        if clash:
            raise SecretExists(f"já existe um segredo chamado {clean_name}")
        affects_calls = rotate or (secret.base_url, secret.header_name, secret.header_prefix) != (url, header, prefix)
        secret.name, secret.base_url, secret.header_name, secret.header_prefix = clean_name, url, header, prefix
        secret.description = (description or "").strip() or None
        if rotate:
            secret.value_encrypted = encrypt_secret(raw)
            secret.value_updated_at = utcnow()
        systems = _active_system_ids(s, secret_id)
    _audit(actor, "external_secret.rotate" if rotate else "external_secret.update", secret_id,
           {"nome": clean_name, "destino": url})
    if affects_calls:
        refresh_gateways(systems)


def systems_using(secret_id: str) -> list[dict]:
    """Sistemas autorizados (para a confirmação de exclusão)."""
    with session_scope() as s:
        rows = s.execute(
            select(ExternalSecretGrant, System)
            .join(System, System.id == ExternalSecretGrant.system_id)
            .where(ExternalSecretGrant.secret_id == secret_id)
            .order_by(System.slug)
        ).all()
        return [{"slug": sys_.slug, "name": sys_.name, "active": g.active, "alias": g.alias} for g, sys_ in rows]


def delete_secret(secret_id: str, actor: User | None = None) -> None:
    _require_admin(actor)
    with session_scope() as s:
        secret = s.get(ExternalSecret, secret_id)
        if secret is None:
            raise SecretNotFound("segredo não encontrado")
        grants = s.execute(
            select(ExternalSecretGrant).where(ExternalSecretGrant.secret_id == secret_id)
        ).scalars().all()
        affected = []
        for g in grants:
            if g.active:
                affected.append(g.system_id)
                _notice(s, g.system_id, "deleted", secret.name, g.alias,
                        "o segredo foi excluído do catálogo e a API deixou de responder neste sistema", actor)
            s.delete(g)
        name = secret.name
        s.flush()
        s.delete(secret)
    _audit(actor, "external_secret.delete", secret_id, {"nome": name})
    # como na revogação: o alias sai do ambiente da app na próxima recriação
    refresh_gateways(affected)


def _active_system_ids(s, secret_id: str) -> list[str]:
    return list(s.execute(
        select(ExternalSecretGrant.system_id).where(
            ExternalSecretGrant.secret_id == secret_id, ExternalSecretGrant.active.is_(True)
        )
    ).scalars())


# --- autorização (admin) -----------------------------------------------------------------------

def _check_limit(max_rpm: int) -> int:
    top = get_settings().api_gateway_max_rpm
    try:
        value = int(max_rpm)
    except (TypeError, ValueError):
        raise InvalidLimit(f"o limite vai de 1 a {top} chamadas por minuto") from None
    if not 1 <= value <= top:
        raise InvalidLimit(f"o limite vai de 1 a {top} chamadas por minuto")
    return value


def suggest_alias(name: str) -> str:
    """Alias sugerido pelo nome no catálogo, no formato aceito (`Open AI` -> `open-ai`)."""
    ascii_name = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9_-]+", "-", ascii_name.lower()).strip("-_")[:120] or "api"


def _alias_in_use(s, system_id: str, key: str, *, exclude: str | None = None, only_active: bool = False) -> bool:
    q = select(ExternalSecretGrant.id).where(
        ExternalSecretGrant.system_id == system_id, ExternalSecretGrant.alias_key == key,
    )
    if exclude is not None:
        q = q.where(ExternalSecretGrant.id != exclude)
    if only_active:
        q = q.where(ExternalSecretGrant.active.is_(True))
    return s.execute(q.limit(1)).first() is not None


def _free_alias(s, system_id: str, alias: str, exclude: str | None = None) -> str:
    """Alias validado e livre no sistema; levanta `InvalidAlias` ou `AliasTaken`."""
    clean = (alias or "").strip()
    if not _ALIAS_RE.match(clean):
        raise InvalidAlias("o alias aceita só letras, dígitos, hífen e sublinhado (até 120)")
    if _alias_in_use(s, system_id, env_key(clean), exclude=exclude):
        raise AliasTaken(f"outra API deste sistema já usa o alias '{clean}' (ou gera a mesma variável)")
    return clean


def suggest_alias_for(secret_id: str, system_id: str) -> str:
    """Alias sugerido ao autorizar o segredo para o sistema, com sufixo se já estiver em uso."""
    with session_scope() as s:
        secret = s.get(ExternalSecret, secret_id)
        if secret is None:
            raise SecretNotFound("segredo não encontrado")
        base = alias = suggest_alias(secret.name)
        n = 2
        while _alias_in_use(s, system_id, env_key(alias)):
            alias = f"{base[:115]}-{n}"
            n += 1
        return alias


def grant_secret(secret_id: str, system_id: str, max_rpm: int, alias: str, actor: User | None = None) -> dict:
    _require_granter(actor)
    limit = _check_limit(max_rpm)
    with session_scope() as s:
        secret = s.get(ExternalSecret, secret_id)
        system = s.get(System, system_id)
        if secret is None or system is None:
            raise SecretNotFound("segredo ou sistema não encontrado")
        exists = s.execute(
            select(ExternalSecretGrant.id).where(
                ExternalSecretGrant.secret_id == secret_id, ExternalSecretGrant.system_id == system_id
            )
        ).first()
        if exists:
            raise GrantExists(f"o segredo já está autorizado para o sistema {system.slug}")
        clean = _free_alias(s, system_id, alias)
        grant = ExternalSecretGrant(
            secret_id=secret_id, system_id=system_id, max_rpm=limit, active=False, alias=clean,
            alias_key=env_key(clean), granted_by_email=actor.email,
        )
        s.add(grant)
        s.flush()
        grant_id, name = grant.id, secret.name
    _audit(actor, "external_secret.grant", secret_id, {"nome": name, "alias": clean, "limite": limit},
           system_id=system_id)
    return {"grant_id": grant_id, "alias": clean}


def set_alias(grant_id: str, alias: str, actor: User | None = None) -> str:
    """Muda o alias de uma autorização desligada: ligada, a app já usa a variável com esse nome."""
    _require_granter(actor)
    with session_scope() as s:
        grant = s.get(ExternalSecretGrant, grant_id)
        if grant is None:
            raise SecretNotFound("autorização não encontrada")
        if grant.active:
            raise InvalidAlias("o alias não muda enquanto a API estiver ligada no sistema")
        clean, old = _free_alias(s, grant.system_id, alias, exclude=grant_id), grant.alias
        if clean == old:
            return clean
        grant.alias, grant.alias_key = clean, env_key(clean)
        system_id, secret_id = grant.system_id, grant.secret_id
        name = s.get(ExternalSecret, secret_id).name
    _audit(actor, "external_secret.alias", secret_id, {"nome": name, "de": old, "para": clean}, system_id=system_id)
    return clean


def revoke_grant(grant_id: str, actor: User | None = None) -> None:
    _require_granter(actor)
    with session_scope() as s:
        grant = s.get(ExternalSecretGrant, grant_id)
        if grant is None:
            raise SecretNotFound("autorização não encontrada")
        secret = s.get(ExternalSecret, grant.secret_id)
        was_active, system_id, alias, name = grant.active, grant.system_id, grant.alias, secret.name
        secret_id = secret.id
        if was_active:
            _notice(s, system_id, "revoked", name, alias,
                    "a autorização foi revogada e a API deixou de responder neste sistema", actor)
        s.delete(grant)
    _audit(actor, "external_secret.revoke", secret_id, {"nome": name, "alias": alias}, system_id=system_id)
    if was_active:
        # o gateway deixa de atender o alias; ele sai do ambiente da app na próxima recriação
        refresh_gateways([system_id])


def set_limit(grant_id: str, max_rpm: int, actor: User | None = None) -> None:
    _require_granter(actor)
    limit = _check_limit(max_rpm)
    with session_scope() as s:
        grant = s.get(ExternalSecretGrant, grant_id)
        if grant is None:
            raise SecretNotFound("autorização não encontrada")
        secret = s.get(ExternalSecret, grant.secret_id)
        old = grant.max_rpm
        grant.max_rpm = limit
        lowered = limit < old and grant.active
        if lowered:
            _notice(s, grant.system_id, "limit_lowered", secret.name, grant.alias,
                    f"o limite caiu de {old} para {limit} chamadas por minuto", actor)
        system_id, active, name = grant.system_id, grant.active, secret.name
    _audit(actor, "external_secret.limit", grant.secret_id, {"nome": name, "limite": limit}, system_id=system_id)
    if active and limit != old:
        refresh_gateways([system_id])


# --- ativação (dono do sistema) ----------------------------------------------------------------

def _check_eligible(system: System) -> None:
    from ..drivers import get_driver
    from .systems import KIND_DEPLOY_ONLY

    if system.kind != KIND_DEPLOY_ONLY and system.execution_mode != ExecutionMode.sandboxed:
        raise NotIsolated(
            "este sistema não isola o agente do gateway (o agente não roda confinado por porta); "
            "a API externa não pode ser ativada nele"
        )
    if not getattr(get_driver(), "supports_api_gateway", False):
        raise GatewayUnsupported("o driver de provisionamento deste portal ainda não oferece o gateway de saída")


def _load_grant(s, system: System, grant_id: str) -> tuple[ExternalSecretGrant, ExternalSecret]:
    grant = s.get(ExternalSecretGrant, grant_id)
    if grant is None or grant.system_id != system.id:
        raise SecretNotFound("segredo não autorizado para este sistema")
    return grant, s.get(ExternalSecret, grant.secret_id)


def activate(system: System, grant_id: str, actor: User | None = None) -> dict:
    """Liga a API com o alias da autorização."""
    _require_system_manager(actor, system)
    _check_eligible(system)
    with session_scope() as s:
        grant, secret = _load_grant(s, system, grant_id)
        alias, key = grant.alias, grant.alias_key
        if grant.active:
            return {"alias": alias, "env": env_name(key)}
        if _alias_in_use(s, system.id, key, exclude=grant_id, only_active=True):
            raise AliasTaken(f"outra API ligada nesta app já usa o alias '{alias}'; fale com um administrador")
        grant.active = True
        secret_id, name = secret.id, secret.name
    _audit(actor, "external_secret.activate", secret_id, {"nome": name, "alias": alias}, system_id=system.id)
    _refresh_systems([system.id])
    return {"alias": alias, "env": env_name(key)}


def deactivate(system: System, grant_id: str, actor: User | None = None) -> None:
    _require_system_manager(actor, system)
    with session_scope() as s:
        grant, secret = _load_grant(s, system, grant_id)
        if not grant.active:
            return
        alias = grant.alias
        grant.active = False
        secret_id, name = secret.id, secret.name
    _audit(actor, "external_secret.deactivate", secret_id, {"nome": name, "alias": alias}, system_id=system.id)
    _refresh_systems([system.id])


def list_system_secrets(system_id: str) -> list[dict]:
    """Projeção do dono: nunca o valor nem o cabeçalho com o valor."""
    with session_scope() as s:
        rows = s.execute(
            select(ExternalSecretGrant, ExternalSecret)
            .join(ExternalSecret, ExternalSecret.id == ExternalSecretGrant.secret_id)
            .where(ExternalSecretGrant.system_id == system_id)
            .order_by(ExternalSecret.name)
        ).all()
        return [
            {
                "grant_id": g.id, "name": sec.name, "description": sec.description or "",
                "base_url": sec.base_url, "max_rpm": g.max_rpm, "active": g.active, "alias": g.alias,
                "env": env_name(g.alias_key) if g.alias_key else None,
            }
            for g, sec in rows
        ]


def list_notices(system_id: str) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(
            select(ExternalSecretNotice)
            .where(ExternalSecretNotice.system_id == system_id, ExternalSecretNotice.dismissed_at.is_(None))
            .order_by(ExternalSecretNotice.created_at.desc())
        ).scalars().all()
        return [
            {"id": n.id, "kind": n.kind, "secret_name": n.secret_name, "alias": n.alias, "detail": n.detail,
             "actor_email": n.actor_email, "created_at": n.created_at.isoformat()}
            for n in rows
        ]


def dismiss_notice(system: System, notice_id: str, actor: User | None = None) -> None:
    _require_system_manager(actor, system)
    with session_scope() as s:
        notice = s.get(ExternalSecretNotice, notice_id)
        if notice is None or notice.system_id != system.id:
            raise SecretNotFound("aviso não encontrado")
        notice.dismissed_at = utcnow()


# --- o que o provisionamento lê ----------------------------------------------------------------

@dataclass(frozen=True)
class _ActiveApi:
    alias: str
    alias_key: str
    secret_name: str
    description: str
    base_url: str
    header_name: str
    header_prefix: str
    value_encrypted: str
    max_rpm: int
    secret_id: str
    value_updated_at: datetime


def _active_apis(system_id: str) -> list[_ActiveApi]:
    with session_scope() as s:
        rows = s.execute(
            select(ExternalSecretGrant, ExternalSecret)
            .join(ExternalSecret, ExternalSecret.id == ExternalSecretGrant.secret_id)
            .where(ExternalSecretGrant.system_id == system_id, ExternalSecretGrant.active.is_(True))
            .order_by(ExternalSecretGrant.created_at, ExternalSecretGrant.id)
        ).all()
        return [
            _ActiveApi(
                alias=g.alias or "", alias_key=g.alias_key or "", secret_name=sec.name,
                description=sec.description or "", base_url=sec.base_url, header_name=sec.header_name,
                header_prefix=sec.header_prefix or "", value_encrypted=sec.value_encrypted, max_rpm=g.max_rpm,
                secret_id=sec.id, value_updated_at=sec.value_updated_at,
            )
            for g, sec in rows
        ]


def has_active_apis(system_id: str) -> bool:
    with session_scope() as s:
        return s.execute(
            select(ExternalSecretGrant.id).where(
                ExternalSecretGrant.system_id == system_id, ExternalSecretGrant.active.is_(True)
            ).limit(1)
        ).first() is not None


def any_system_uses_apis() -> bool:
    """Algum sistema que a reconciliação confere tem API externa ativa."""
    with session_scope() as s:
        return s.execute(
            select(ExternalSecretGrant.id).join(System, System.id == ExternalSecretGrant.system_id).where(
                ExternalSecretGrant.active.is_(True),
                System.status.not_in([SystemStatus.archived, SystemStatus.provisioning]),
            ).limit(1)
        ).first() is not None


def app_env(system_id: str) -> dict[str, str]:
    """`EXTERNAL_API_<ALIAS>` da app: só o endereço local do gateway, nunca o valor."""
    return {env_name(a.alias_key): gateway_url(a.alias_key) for a in _active_apis(system_id)}


def agent_context(system_id: str) -> list[dict]:
    """O que o agente precisa para escrever a app (D12): nunca o valor."""
    return [
        {"alias": a.alias, "env": env_name(a.alias_key), "base_url": a.base_url, "description": a.description}
        for a in _active_apis(system_id)
    ]


def agents_md_section(system_id: str) -> str:
    """Seção do AGENTS.md materializado com as APIs externas ativas (D12); vazio sem nenhuma."""
    apis = agent_context(system_id)
    if not apis:
        return ""
    lines = [
        "",
        "## APIs externas deste sistema (gateway de saída)",
        "- Cada API abaixo é chamada pelo endereço local da variável de ambiente indicada: use o valor",
        "  dela como URL base (ex.: `base_url=os.environ[\"EXTERNAL_API_OPENAI\"]` no SDK).",
        "- O gateway acrescenta a credencial sozinho: NÃO envie cabeçalho de autenticação, NÃO peça",
        "  chaves ao editor e NUNCA grave chaves no código. A chave não existe neste container.",
        "- Só a app alcança o gateway; para testar, rode a app e chame a rota dela.",
        "",
    ]
    for api in apis:
        desc = f" — {api['description']}" if api["description"] else ""
        lines.append(f"- `{api['env']}` → {api['base_url']}{desc}")
    return "\n".join(lines) + "\n"


# --- reaplicação -------------------------------------------------------------------------------

_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(system_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(system_id, threading.Lock())


def refresh_gateways(system_ids: list[str]) -> None:
    """Confere o sidecar do gateway depois de revogar, excluir, editar o segredo, mudar o limite ou o
    acesso à internet. O vigente busca a mudança no portal em até 5 segundos e não é tocado; só é
    trocado o não vigente, que pode ser do modelo antigo, com os valores no ambiente. No Kubernetes, o
    que é reaplicado é a política de rede, com a porta dos destinos. Sistema arquivado
    não tem containers e é ignorado. Fora do request e serializado por sistema."""
    ids = list(dict.fromkeys(system_ids))
    if not ids:
        return

    def work() -> None:
        from ..provisioning import refresh_api_gateway
        from .systems import get_system

        for sid in ids:
            try:
                with _lock_for(sid):
                    system = get_system(sid)
                    if system is not None and system.status != SystemStatus.archived:
                        refresh_api_gateway(system)
            except Exception:
                log.exception("não foi possível reaplicar o gateway do sistema %s", sid)

    threading.Thread(target=work, daemon=True, name=f"refresh-apigw-{len(ids)}").start()


def _refresh_systems(system_ids: list[str]) -> None:
    """Ativar e desativar mudam `EXTERNAL_API_*` no ambiente da app: recria o sistema
    (mesmo caminho das conexões), o que recria o gateway junto."""
    from .connections import _refresh_systems as refresh

    if system_ids:
        refresh(system_ids)


# --- registro das chamadas (D9) ------------------------------------------------------------------

_OUTCOMES = {
    "ok", "upstream_error", "rate_limited", "unavailable", "internet_off", "blocked_destination",
    "upstream_failure", "leak_blocked", "bad_request", "credential_unavailable",
}
_MAX_BATCH = 500
_MAX_INT = 2**31 - 1  # maior valor das colunas inteiras
_last_purge = {"at": 0.0}


def _clip(value, size: int) -> str:
    """Texto que o banco aceita: sem NUL nem substituto solto (que o UTF-8 não codifica), cortado."""
    text = str(value or "").replace("\x00", "")
    return text.encode("utf-8", "ignore").decode()[:size]


def _int(value) -> int:
    """Número de 0 a `_MAX_INT`; o que não for número vira 0."""
    if isinstance(value, bool):
        return 0
    try:
        return min(max(0, int(value)), _MAX_INT)
    except (TypeError, ValueError, OverflowError):
        return 0


def _status(value) -> int | None:
    """Status inteiro dentro da faixa da coluna, ou None."""
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= _MAX_INT:
        return None
    return value


def record_calls(system_id: str, calls: list[dict]) -> int:
    """Grava o lote enviado pelo sidecar; campos fora do esperado são ignorados ou cortados."""
    if not system_id or not isinstance(calls, list):
        return 0
    rows = []
    for c in calls[:_MAX_BATCH]:
        if not isinstance(c, dict):
            continue
        outcome = c.get("outcome")
        if not isinstance(outcome, str) or outcome not in _OUTCOMES:
            outcome = "bad_request"
        rows.append(ExternalApiCall(
            system_id=_clip(system_id, 32), alias=_clip(c.get("alias"), 120),
            secret_name=_clip(c.get("secret_name"), 120), method=_clip(str(c.get("method") or "").upper(), 10),
            path=_clip(c.get("path"), 300).split("?", 1)[0], status=_status(c.get("status")),
            outcome=outcome, request_bytes=_int(c.get("request_bytes")),
            response_bytes=_int(c.get("response_bytes")), duration_ms=_int(c.get("duration_ms")),
        ))
    if rows:
        with session_scope() as s:
            s.add_all(rows)
    _maybe_purge()
    return len(rows)


def _maybe_purge() -> None:
    now = time.monotonic()
    if now - _last_purge["at"] < 3600:
        return
    _last_purge["at"] = now
    purge_old_calls()


def purge_old_calls(days: int | None = None) -> int:
    keep = days if days is not None else get_settings().api_gateway_call_retention_days
    cutoff = utcnow() - timedelta(days=keep)
    with session_scope() as s:
        result = s.execute(delete(ExternalApiCall).where(ExternalApiCall.created_at < cutoff))
        return result.rowcount or 0


def list_calls(system_id: str, limit: int = 500) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(
            select(ExternalApiCall)
            .where(ExternalApiCall.system_id == system_id)
            .order_by(ExternalApiCall.created_at.desc())
            .limit(limit)
        ).scalars().all()
        return [
            {"alias": r.alias, "secret_name": r.secret_name, "method": r.method, "path": r.path,
             "status": r.status, "outcome": r.outcome, "request_bytes": r.request_bytes,
             "response_bytes": r.response_bytes, "duration_ms": r.duration_ms,
             "created_at": r.created_at.isoformat()}
            for r in rows
        ]
