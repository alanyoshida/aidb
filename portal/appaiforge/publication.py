"""Situação da publicação de uma app em linguagem do dia a dia (change permissoes-e-conversa-em-foco,
D6; spec system-git-remote, "Publicação em linguagem do dia a dia"). Só lê o banco: a consulta ao
GitLab é de `git_sync.refresh_approval`, fora da montagem da página."""

from __future__ import annotations

from .git_sync import BLOCKED_STATES
from .models import System

UNAVAILABLE = "unavailable"  # app ainda não ligada ao GitLab
REQUESTED = "requested"  # idem, com pedido ao administrador em aberto
BLOCKED = "blocked"  # conflito ou servidor trocado: só um admin resolve
WAITING = "waiting"  # pedido de aprovação aberto
CLOSED = "closed"  # pedido fechado sem aprovação
NEW = "new"  # versões que ainda não foram enviadas para aprovação
APPROVED = "approved"
NOTHING = "nothing"


def new_versions(versions: list[dict], sent_sha: str | None, sent_at: str | None) -> int:
    """Versões posteriores à do último envio. `versions` vem da mais nova para a mais antiga. Se a
    versão enviada não está mais no histórico (excluída), vale a data do envio."""
    shas = [v["git_sha"] for v in versions]
    if sent_sha in shas:
        return shas.index(sent_sha)
    if sent_at is None:
        return len(versions)
    return sum(1 for v in versions if v["created_at"] > sent_at)


def choose_state(remote: dict | None, *, requested: bool, new: int) -> str:
    if remote is None or not remote["enabled"]:
        return REQUESTED if requested else UNAVAILABLE
    if remote["state"] in BLOCKED_STATES:
        return BLOCKED
    if remote["mr_state"] in ("opened", "locked"):
        return WAITING
    if remote["mr_state"] == "closed":
        return CLOSED
    if new:
        return NEW
    return APPROVED if remote["mr_state"] == "merged" else NOTHING


def publication(system: System) -> dict:
    from . import checkpoints
    from .services import admin_requests, git_remote

    remote = git_remote.get_view(system)
    setup = admin_requests.get_open(system.id, admin_requests.GIT_SETUP)
    conflict = admin_requests.get_open(system.id, admin_requests.GIT_CONFLICT)
    new = new_versions(checkpoints.list_checkpoints(system), remote["mr_sha"], remote["mr_sent_at"]) if remote else 0
    state = choose_state(remote, requested=setup is not None, new=new)
    request = conflict if state == BLOCKED else setup
    tracked = remote is not None and remote["mr_state"] is not None
    return {
        "state": state,
        "new": new,
        "requested_at": request["created_at"] if request else None,
        "sent_at": remote["mr_sent_at"] if tracked else None,
        "checked_at": remote["mr_checked_at"] if tracked else None,
        "url": remote["last_mr_url"] if tracked else None,
    }
