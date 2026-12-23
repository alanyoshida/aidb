"""Pedidos do dono de uma app ao administrador (change permissoes-e-conversa-em-foco, D7; spec
admin-requests): ligar a app ao GitLab e resolver um conflito com o repositório.

No máximo um pedido aberto por app e motivo (índice único parcial). O pedido encerra sozinho quando
o motivo acaba (`close`, chamado por `git_remote` e `git_sync`) ou quando um admin o dispensa."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..auth import current_identity
from ..db import session_scope
from ..models import AdminRequest, System, SystemStatus, User, utcnow
from ..rbac import NotPermitted, require_manager
from . import audit

GIT_SETUP = "git_setup"
GIT_CONFLICT = "git_conflict"
REASON_LABELS = {GIT_SETUP: "ligar ao GitLab", GIT_CONFLICT: "resolver um conflito com o GitLab"}


def _view(row: AdminRequest) -> dict:
    return {"id": row.id, "system_id": row.system_id, "reason": row.reason, "author_email": row.author_email,
            "created_at": row.created_at.isoformat()}


def _open_row(s, system_id: str, reason: str) -> AdminRequest | None:
    return s.execute(
        select(AdminRequest).where(
            AdminRequest.system_id == system_id, AdminRequest.reason == reason, AdminRequest.closed_at.is_(None),
        )
    ).scalar_one_or_none()


def _audit(actor: User | None, action: str, view: dict) -> None:
    audit.record(
        actor_id=actor.id if actor else None, actor_email=actor.email if actor else None, action=action,
        resource_type="admin_request", resource_id=view["id"], system_id=view["system_id"],
        details={"motivo": REASON_LABELS[view["reason"]]},
    )


def get_open(system_id: str, reason: str) -> dict | None:
    with session_scope() as s:
        row = _open_row(s, system_id, reason)
        return _view(row) if row is not None else None


def create(system: System, actor: User, reason: str) -> dict:
    """Registra o pedido; se já houver um aberto pelo mesmo motivo, devolve o existente."""
    require_manager(actor, system)
    if reason not in REASON_LABELS:
        raise ValueError(f"motivo desconhecido: {reason}")
    existing = get_open(system.id, reason)
    if existing is not None:
        return existing
    try:
        with session_scope() as s:
            row = AdminRequest(system_id=system.id, reason=reason, author_email=actor.email)
            s.add(row)
            s.flush()
            view = _view(row)
    except IntegrityError:  # outra aba pediu no mesmo instante
        return get_open(system.id, reason)
    _audit(actor, "admin_request.create", view)
    return view


def close(system_id: str, reason: str, actor: User | None = None) -> None:
    """Encerra o pedido aberto porque o motivo acabou. Sem pedido aberto, não faz nada."""
    with session_scope() as s:
        row = _open_row(s, system_id, reason)
        if row is None:
            return
        row.closed_at, row.closed_by_email = utcnow(), actor.email if actor else None
        view = _view(row)
    _audit(actor, "admin_request.close", view)


def _require_admin(actor: User | None) -> None:
    current = current_identity(actor)
    if current is None or not current.is_admin:
        raise NotPermitted("permissão insuficiente: só um administrador vê e atende os pedidos")


def dismiss(request_id: str, actor: User) -> None:
    _require_admin(actor)
    with session_scope() as s:
        row = s.get(AdminRequest, request_id)
        if row is None or row.closed_at is not None:
            return
        row.closed_at, row.closed_by_email, row.dismissed = utcnow(), actor.email, True
        view = _view(row)
    _audit(actor, "admin_request.dismiss", view)


def _open_filter():
    return (AdminRequest.closed_at.is_(None), System.status != SystemStatus.archived)


def count_open(actor: User) -> int:
    _require_admin(actor)
    with session_scope() as s:
        return s.execute(
            select(func.count()).select_from(AdminRequest).join(System, System.id == AdminRequest.system_id)
            .where(*_open_filter())
        ).scalar_one()


def list_open(actor: User) -> list[dict]:
    """Pedidos abertos, do mais antigo ao mais novo, com o nome da app."""
    _require_admin(actor)
    with session_scope() as s:
        rows = s.execute(
            select(AdminRequest, System.name).join(System, System.id == AdminRequest.system_id)
            .where(*_open_filter()).order_by(AdminRequest.created_at)
        ).all()
        return [{**_view(row), "system_name": name, "reason_label": REASON_LABELS.get(row.reason, row.reason)}
                for row, name in rows]


def delete_for_system(system_id: str) -> None:
    with session_scope() as s:
        for row in s.execute(select(AdminRequest).where(AdminRequest.system_id == system_id)).scalars():
            s.delete(row)
