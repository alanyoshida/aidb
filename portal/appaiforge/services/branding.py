"""Marca do portal: nome e logo (change logo-e-nome-do-portal, D2/D3/D5).

Só admin altera. Sem linha em `portal_branding` vale o padrão: nome "AIDB" e nenhum logo."""

from dataclasses import dataclass

from sqlalchemy import select

from ..db import session_scope
from ..models import PortalBranding, User, utcnow
from . import audit, images
from .systems import NotPermitted

DEFAULT_NAME = "AIDB"
NAME_MAX = 40
LOGO_MAX_BYTES = 1 * 1024 * 1024


class InvalidBrandName(Exception):
    pass


@dataclass(frozen=True)
class Branding:
    name: str
    logo_version: int | None  # None = sem logo; senão, versão para a URL da imagem


def _require_admin(actor: User) -> None:
    if not actor.is_admin:
        raise NotPermitted("somente admins podem alterar a marca do portal")


def get_branding() -> Branding:
    """Nome e versão do logo, sem carregar os bytes da imagem."""
    with session_scope() as s:
        row = s.execute(
            select(PortalBranding.brand_name, PortalBranding.logo_updated_at, PortalBranding.logo_content_type)
            .where(PortalBranding.id == 1)
        ).first()
    if row is None:
        return Branding(DEFAULT_NAME, None)
    name, logo_updated_at, content_type = row
    version = int(logo_updated_at.timestamp() * 1000) if (logo_updated_at and content_type) else None
    return Branding(name or DEFAULT_NAME, version)


def get_logo() -> tuple[str, bytes] | None:
    with session_scope() as s:
        row = s.get(PortalBranding, 1)
        if row is None or not row.logo_content_type or row.logo_data is None:
            return None
        return row.logo_content_type, bytes(row.logo_data)


def _row(s) -> PortalBranding:
    row = s.get(PortalBranding, 1)
    if row is None:
        row = PortalBranding(id=1, brand_name=DEFAULT_NAME)
        s.add(row)
    return row


def set_brand_name(name: str, actor: User) -> None:
    _require_admin(actor)
    new_name = (name or "").strip()
    if not new_name:
        raise InvalidBrandName("informe o nome da marca")
    if len(new_name) > NAME_MAX:
        raise InvalidBrandName(f"o nome da marca tem no máximo {NAME_MAX} caracteres")
    old = get_branding().name
    with session_scope() as s:
        _row(s).brand_name = new_name
    audit.record(
        actor_id=actor.id, actor_email=actor.email, action="portal.branding.name", resource_type="portal",
        details={"old": old, "new": new_name},
    )


def set_logo(data: bytes, actor: User) -> None:
    """Grava ou substitui o logo; levanta `images.ImageTooLarge`/`images.InvalidImage` se inválido."""
    _require_admin(actor)
    content_type = images.validate_image(data, LOGO_MAX_BYTES)
    with session_scope() as s:
        row = _row(s)
        row.logo_content_type = content_type
        row.logo_data = data
        row.logo_updated_at = utcnow()
    audit.record(
        actor_id=actor.id, actor_email=actor.email, action="portal.branding.logo.set", resource_type="portal",
        details={"content_type": content_type, "bytes": len(data)},
    )


def remove_logo(actor: User) -> None:
    _require_admin(actor)
    with session_scope() as s:
        row = s.get(PortalBranding, 1)
        if row is not None:
            row.logo_content_type = None
            row.logo_data = None
            row.logo_updated_at = None
    audit.record(
        actor_id=actor.id, actor_email=actor.email, action="portal.branding.logo.remove", resource_type="portal",
    )
