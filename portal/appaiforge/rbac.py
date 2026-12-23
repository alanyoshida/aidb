"""Guardas de capacidade e visibilidade de sistemas (specs portal-identity, system-management)."""

from sqlalchemy import select

from .db import session_scope
from .models import Group, GroupMember, System, SystemGroup, User, UserType


class NotPermitted(Exception):
    """Quem pede a ação não tem permissão para ela; a mensagem pode ir para a tela."""


def can_create_systems(user: User) -> bool:
    """Somente editores criam sistemas; admin também pode (acesso total)."""
    return user.type in (UserType.editor, UserType.admin)


def can_manage_catalog(user: User) -> bool:
    """Catálogo de conexões e autorizações por sistema (change add-db-manager-role, D1):
    admin ou quem tem a capacidade de DB Manager, qualquer que seja o tipo global."""
    return user.type == UserType.admin or bool(getattr(user, "db_manager", False))


def can_chat(user: User) -> bool:
    return user.type in (UserType.editor, UserType.admin)


def visible_system_ids(user: User) -> set[str]:
    """Sistemas que o usuário pode ver/acessar: dono, admin (todos), grupos.

    Aceita `User` ou `auth.Principal`. Pertença a grupos (change add-oidc-sso, D6):
    `group_names` ausente/None -> pelo banco (`group_members`, modo local); tupla de
    nomes (modo oidc) -> grupos cadastrados cujo nome casa exatamente (sensível a
    maiúsculas) com um nome vindo do token.
    """
    group_names = getattr(user, "group_names", None)
    with session_scope() as s:
        if user.type == UserType.admin:
            return set(s.execute(select(System.id)).scalars())
        owned = set(s.execute(select(System.id).where(System.owner_id == user.id)).scalars())
        if group_names is None:
            via_group_q = (
                select(SystemGroup.system_id)
                .join(GroupMember, GroupMember.group_id == SystemGroup.group_id)
                .where(GroupMember.user_id == user.id)
            )
        elif group_names:
            via_group_q = (
                select(SystemGroup.system_id)
                .join(Group, Group.id == SystemGroup.group_id)
                .where(Group.name.in_(list(group_names)))
            )
        else:
            return owned
        return owned | set(s.execute(via_group_q).scalars())


def can_access_system(user: User, system_id: str) -> bool:
    if user.type == UserType.admin:
        return True
    return system_id in visible_system_ids(user)


def can_manage_system(user: User, system: System) -> bool:
    """Dono ou admin: as ações do dia a dia da app (ADR 0038)."""
    if user.type == UserType.admin:
        return True
    return system.owner_id == user.id


def can_configure_system(user: User, system: System) -> bool:
    """Configuração técnica da app (git, LLM, rede, código, auditoria, arquivar e excluir): só admin,
    mesmo quando o dono é DB Manager (ADR 0038)."""
    return user.type == UserType.admin


def _allowed(rule, actor: User | None, *args) -> bool:
    from .auth import current_identity

    current = current_identity(actor)
    return current is not None and rule(current, *args)


def manages_system(actor: User | None, system: System) -> bool:
    """`can_manage_system` com a permissão vigente de `actor`; sem `actor`, falso."""
    return _allowed(can_manage_system, actor, system)


def manages_catalog(actor: User | None) -> bool:
    return _allowed(can_manage_catalog, actor)


def configures_system(actor: User | None, system: System) -> bool:
    """`can_configure_system` com a permissão vigente de `actor`; sem `actor`, falso."""
    return _allowed(can_configure_system, actor, system)


def require_manager(actor: User | None, system: System) -> None:
    if not manages_system(actor, system):
        raise NotPermitted("permissão insuficiente: só o dono da app ou um administrador pode fazer isso")


def require_configurator(actor: User | None, system: System) -> None:
    if not configures_system(actor, system):
        raise NotPermitted("permissão insuficiente: só um administrador pode fazer isso")


def group_names_of(user: User) -> list[str]:
    """Nomes dos grupos cadastrados do usuário — entregues à app na identidade (D9).

    Modo local: pela tabela de membros. Modo oidc: nomes do token que casam com um grupo
    cadastrado (os demais não têm efeito no portal e não são repassados)."""
    group_names = getattr(user, "group_names", None)
    with session_scope() as s:
        if group_names is None:
            q = (
                select(Group.name)
                .join(GroupMember, GroupMember.group_id == Group.id)
                .where(GroupMember.user_id == user.id)
            )
        elif group_names:
            q = select(Group.name).where(Group.name.in_(list(group_names)))
        else:
            return []
        return sorted(s.execute(q).scalars())
