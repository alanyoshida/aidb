"""Autenticação e sessões server-side (specs portal-identity, oidc-authentication).

O cookie guarda um token aleatório T; o banco guarda sha256(T) com expiração.
Logout apaga a sessão — requisições posteriores com o mesmo cookie são recusadas.
O cookie é HttpOnly e gravado por rotas HTTP (`/auth/local`, `/auth/callback`),
nunca por JavaScript (change add-oidc-sso, D3).

Toda requisição autenticada resolve um `Principal` — quem é o usuário nesta
requisição —, independente do modo de autenticação:
- modo local: tipo e grupos vêm do banco (`users.type`, `group_members`);
- modo oidc: tipo e grupos vêm do snapshot do token gravado na sessão e
  revalidado periodicamente junto ao IdP.
"""

import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import or_, select

from . import telemetry
from .config import get_settings
from .db import session_scope
from .models import Session as DbSession
from .models import User, UserType, utcnow
from .security import hash_password, legacy_cost_hash, password_needs_rehash, verify_password

COOKIE_NAME = "appaiforge_session"

_log = telemetry.get_logger()


class LoginRejected(Exception):
    """Credenciais inválidas ou conta desativada — a UI trata com mensagem genérica."""


@dataclass(frozen=True)
class Principal:
    """Identidade efetiva da requisição. Expõe os mesmos atributos de `User` que as
    páginas e serviços usam, para circular no lugar dele.

    `group_names is None` significa "pertença a grupos pelo banco" (modo local);
    uma tupla é a lista de nomes de grupo vinda do token (modo oidc).
    """

    id: str
    email: str
    type: UserType
    theme: str
    active: bool
    auth_method: str
    break_glass: bool
    group_names: tuple[str, ...] | None
    session_id: str | None = None
    # Capacidade de DB Manager (change add-db-manager-role, D1): do banco no modo local, do
    # snapshot do token no modo oidc.
    db_manager: bool = False

    @property
    def is_admin(self) -> bool:
        return self.type == UserType.admin

    @property
    def is_db_manager(self) -> bool:
        return self.db_manager

    @property
    def is_editor(self) -> bool:
        return self.type == UserType.editor


def _token_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(
    user_id: str,
    *,
    auth_method: str = "local",
    ttl: timedelta | None = None,
    user_type: str | None = None,
    groups: list[str] | None = None,
    db_manager: bool | None = None,
    refresh_token_enc: str | None = None,
    id_token_enc: str | None = None,
    revalidate_at: datetime | None = None,
) -> str:
    """Cria a sessão no banco e devolve o token do cookie (só o hash é persistido)."""
    token = secrets.token_urlsafe(32)
    with session_scope() as s:
        s.add(DbSession(
            id=_token_fingerprint(token),
            user_id=user_id,
            expires_at=utcnow() + (ttl or timedelta(days=get_settings().session_ttl_days)),
            last_used_at=utcnow(),
            auth_method=auth_method,
            user_type=user_type,
            groups=groups,
            db_manager=db_manager,
            refresh_token_enc=refresh_token_enc,
            id_token_enc=id_token_enc,
            revalidate_at=revalidate_at,
        ))
        user = s.get(User, user_id)
        if user is not None:
            user.last_login_at = utcnow()
    return token


# De quanto em quanto tempo o uso de uma sessão é regravado: evita uma escrita por pedido.
_TOUCH_EVERY = timedelta(minutes=5)


def _session_alive(sess: DbSession) -> bool:
    """A sessão não passou do prazo total nem ficou parada além do limite de inatividade."""
    now = utcnow()
    if sess.expires_at < now:
        return False
    idle_hours = get_settings().session_idle_hours
    if idle_hours <= 0:
        return True
    return (sess.last_used_at or sess.created_at) + timedelta(hours=idle_hours) >= now


# Por quanto tempo o token anterior ainda vale depois da troca: as abas abertas continuam com ele.
_ROTATION_GRACE = timedelta(hours=12)


def _find_session(s, token: str) -> DbSession | None:
    """Sessão do token do cookie: pelo token atual ou pelo anterior, dentro da tolerância."""
    fingerprint = _token_fingerprint(token)
    sess = s.get(DbSession, fingerprint)
    if sess is not None and sess.token_hash is None:
        return sess
    sess = s.execute(select(DbSession).where(or_(
        DbSession.token_hash == fingerprint, DbSession.previous_token_hash == fingerprint,
    ))).scalar_one_or_none()
    if sess is None or sess.token_hash == fingerprint:
        return sess
    return sess if sess.rotated_at + _ROTATION_GRACE >= utcnow() else None


def rotate_session_token(token: str | None) -> tuple[str, int] | None:
    """Troca o token da sessão quando já passou o prazo; devolve o novo e quantos segundos restam à
    sessão, ou None quando não há o que trocar. O prazo total da sessão não muda."""
    hours = get_settings().session_rotate_hours
    if not token or hours <= 0:
        return None
    fingerprint = _token_fingerprint(token)
    with session_scope() as s:
        found = _find_session(s, token)
        if found is None:
            return None
        # relê sob lock: duas páginas abertas juntas trocariam o token duas vezes, e o navegador
        # ficaria com o que não vale mais
        sess = s.execute(select(DbSession).where(DbSession.id == found.id).with_for_update()
                         .execution_options(populate_existing=True)).scalar_one_or_none()
        now = utcnow()
        if (sess is None or (sess.token_hash or sess.id) != fingerprint or not _session_alive(sess)
                or (sess.rotated_at or sess.created_at) + timedelta(hours=hours) > now):
            return None
        new_token = secrets.token_urlsafe(32)
        sess.previous_token_hash, sess.token_hash = fingerprint, _token_fingerprint(new_token)
        sess.rotated_at = now
        return new_token, int((sess.expires_at - now).total_seconds())


def _touch(sess: DbSession) -> None:
    now = utcnow()
    if sess.last_used_at is None or now - sess.last_used_at >= _TOUCH_EVERY:
        sess.last_used_at = now


def session_ttl_for(user: User) -> timedelta:
    if user.break_glass:
        return timedelta(hours=get_settings().breakglass_session_hours)
    return timedelta(days=get_settings().session_ttl_days)


_DUMMY_HASH: str | None = None


def _dummy_hash() -> str:
    """Hash de uma senha aleatória, com os mesmos parâmetros dos hashes reais."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_urlsafe(32))
    return _DUMMY_HASH


_LEGACY_DUMMY_HASH: str | None = None


def _legacy_dummy_hash() -> str:
    global _LEGACY_DUMMY_HASH
    if _LEGACY_DUMMY_HASH is None:
        _LEGACY_DUMMY_HASH = legacy_cost_hash(secrets.token_urlsafe(32))
    return _LEGACY_DUMMY_HASH


def _even_out_refusal(password: str, stored: str) -> None:
    """Completa o trabalho de um login recusado para ele custar sempre o mesmo: uma derivação no
    custo atual e uma no custo antigo.

    Enquanto há contas com hash antigo, conferir a senha delas é ~10x mais rápido que conferir
    contra o hash de descarte de um e-mail inexistente, e a resposta rápida revelaria que a conta
    existe e ainda não entrou depois da atualização. A conferência já feita cobriu um dos dois
    custos; aqui vai o outro, contra um hash de descarte."""
    verify_password(password, _dummy_hash() if password_needs_rehash(stored) else _legacy_dummy_hash())


def authenticate(email: str, password: str) -> str:
    """Valida credenciais locais e cria sessão; devolve o token do cookie.

    Levanta LoginRejected com motivo único para e-mail inexistente, senha
    errada ou conta desativada (não revelar qual campo falhou). No modo oidc,
    só o admin break-glass tem credencial local (spec oidc-authentication).
    E-mail ou senha em branco nunca entram, mesmo que exista uma conta antiga assim.
    """
    from .auth_mode import is_oidc

    normalized_email = email.strip().lower()
    with session_scope() as s:
        user = s.execute(select(User).where(User.email == normalized_email)).scalar_one_or_none()
        # O hash é sempre calculado, contra um hash de descarte quando não há conta ou senha:
        # sem isso a resposta para e-mail inexistente saía ~12x mais rápida e revelava quais
        # contas existem, apesar da mensagem única.
        stored = user.password_hash if user is not None and user.password_hash else _dummy_hash()
        password_ok = verify_password(password, stored)
        ok = (
            bool(normalized_email and password)
            and user is not None
            and user.active
            and bool(user.password_hash)
            and password_ok
            and (user.break_glass or not is_oidc())
        )
        if not ok:
            _even_out_refusal(password, stored)
            _log.info("tentativa de login falhou", extra={"email": normalized_email, "result": "falha"})
            raise LoginRejected()
        # Custo do hash subiu: regrava com a senha que acabou de ser conferida. O break-glass fica de
        # fora, porque o hash dele vem do ambiente e é reescrito a cada partida do portal.
        if not user.break_glass and password_needs_rehash(user.password_hash):
            user.password_hash = hash_password(password)
        user_id, ttl = user.id, session_ttl_for(user)
        method = "break_glass" if user.break_glass else "local"
    _log.info("login bem-sucedido", extra={"email": normalized_email, "user_id": user_id, "result": "sucesso"})
    return create_session(user_id, auth_method=method, ttl=ttl)


# Revalidação de sessões oidc junto ao IdP; registrada por `oidc.py` (evita import
# circular). Recebe o id da sessão e devolve False quando a sessão deve morrer.
_revalidator: Callable[[str], bool] | None = None


def set_revalidator(fn: Callable[[str], bool] | None) -> None:
    global _revalidator
    _revalidator = fn


def resolve_principal(token: str | None) -> Principal | None:
    if not token:
        return None
    with session_scope() as s:
        sess = _find_session(s, token)
        if sess is None or not _session_alive(sess):
            return None
        sid = sess.id
        _touch(sess)
        needs_revalidation = (
            sess.auth_method == "oidc" and sess.revalidate_at is not None and sess.revalidate_at <= utcnow()
        )
    if needs_revalidation:
        if _revalidator is None or not _revalidator(sid):
            return None
    with session_scope() as s:
        sess = s.get(DbSession, sid)
        if sess is None:
            return None
        user = s.get(User, sess.user_id)
        if user is None or not user.active:
            return None
        return _principal(user, sess)


def _principal(user: User, sess: DbSession) -> Principal:
    if sess.auth_method == "oidc":
        user_type = UserType(sess.user_type)
        group_names: tuple[str, ...] | None = tuple(sess.groups or ())
        db_manager = bool(sess.db_manager)
    else:
        user_type = user.type
        group_names = None
        db_manager = bool(user.db_manager)
    return Principal(
        id=user.id,
        email=user.email,
        type=user_type,
        theme=user.theme,
        active=user.active,
        auth_method=sess.auth_method,
        break_glass=user.break_glass,
        group_names=group_names,
        session_id=sess.id,
        db_manager=db_manager,
    )


def current_identity(actor: "User | Principal | None") -> "User | Principal | None":
    """A identidade de `actor` como está agora, ou None se ele não pode mais agir.

    As telas guardam o usuário da montagem da página; quem perdeu a permissão, foi desativado ou
    saiu do portal com a página aberta não pode continuar agindo com ela (change
    permissoes-e-conversa-em-foco, D2). Não consulta o IdP: no modo oidc vale o snapshot da sessão."""
    if actor is None:
        return None
    session_id = getattr(actor, "session_id", None)
    with session_scope() as s:
        user = s.get(User, actor.id)
        if user is None or not user.active:
            return None
        if session_id is not None:
            sess = s.get(DbSession, session_id)
            if sess is None or sess.user_id != user.id or not _session_alive(sess):
                return None
            _touch(sess)
            return _principal(user, sess)
        if isinstance(actor, Principal):
            return actor
        s.expunge(user)
        return user


# Nome histórico: as páginas e testes chamam `resolve_user`; devolve um Principal.
resolve_user = resolve_principal


def end_session(token: str | None) -> str | None:
    """Apaga a sessão; devolve o id_token cifrado (sessões oidc) para o logout federado."""
    if not token:
        return None
    with session_scope() as s:
        sess = _find_session(s, token)
        if sess is None:
            return None
        id_token_enc = sess.id_token_enc
        s.delete(sess)
        return id_token_enc


def logout(token: str | None) -> None:
    end_session(token)


def create_user(email: str, password: str, user_type: str) -> User:
    """Cria um usuário com credencial local. E-mail e senha são obrigatórios: uma conta em branco
    deixaria entrar quem enviasse o formulário de login vazio."""
    normalized_email = (email or "").strip().lower()
    if not normalized_email:
        raise ValueError("informe o e-mail")
    if not (password or "").strip():
        raise ValueError("informe a senha")
    with session_scope() as s:
        user = User(
            email=normalized_email,
            password_hash=hash_password(password),
            type=UserType(user_type),
        )
        s.add(user)
        s.flush()
        s.expunge(user)
        return user
