"""Serviço de conexões de banco (specs db-connections, db-connection-access).

Desde a change add-db-manager-role (ADR 0036) as conexões formam um catálogo único, gerido por
quem tem a capacidade de DB Manager (ou por um admin). Uma conexão chega a um sistema por uma
autorização (`DbConnectionGrant`), em que quem gere o catálogo define o alias e o modo de acesso
(ADR 0038), e só é entregue ao agente e à app depois que quem gerencia o sistema a liga.

Senhas são cifradas em repouso (ADR 0007), nunca retornadas pela interface
e nunca registradas em logs. O teste de conectividade é obrigatório antes de
salvar (spec: conexão inválida é recusada).
"""

import base64
import contextlib
import json
import logging
import re
import ssl
import tempfile
from dataclasses import dataclass
from urllib.parse import quote

import psycopg
from cryptography.fernet import InvalidToken
from sqlalchemy import select

from ..db import session_scope
from ..models import (
    ACCESS_MODES,
    DbConnection,
    DbConnectionGrant,
    System,
    SystemConnectionNotice,
    User,
    utcnow,
)
from ..rbac import manages_catalog, manages_system
from ..security import decrypt_secret, encrypt_secret
from . import audit

log = logging.getLogger(__name__)


class ConnectionFailed(Exception):
    """Teste de conectividade falhou (host inacessível ou credenciais erradas)."""


class NameTaken(Exception):
    pass


class NotFound(Exception):
    pass


class GrantExists(Exception):
    """A conexão já está autorizada para o sistema."""


class InvalidAlias(ValueError):
    pass


class AliasTaken(Exception):
    pass


class InvalidMode(ValueError):
    """Modo desconhecido ou que não se aplica ao tipo da conexão."""


class NeedsConfirmation(Exception):
    """A ação afeta outros sistemas e precisa ser confirmada; `systems` lista quais."""

    def __init__(self, message: str, systems: list[dict]):
        super().__init__(message)
        self.systems = systems


_SCHEMES = {"postgres": "postgresql", "mysql": "mysql"}
# nome de host ou IPv4: nada que mude a leitura da URL do DSN (`@`, `/`, `:`, `?`, `#`)
_HOST_RE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9._-]*[A-Za-z0-9])?")
_USERINFO_SAFE = "!$&'()*+,;=-._~"


def connection_string(conn: DbConnection, password: str) -> str:
    if conn.kind == "bigquery":
        b64 = base64.urlsafe_b64encode(password.encode()).decode()
        return f"bigquery://{conn.host}/{conn.database}?credentials_base64={b64}"
    scheme = _SCHEMES.get(conn.kind, "postgresql")
    # Cada parte vai codificada (pentest A-31): sem isso, uma senha como `x@outro-host:5432/db#`
    # trocava o destino da conexão, passando ao largo da validação de host. `:` fica cru na senha
    # e os delimitadores de sub-componente nos dois, que a URL aceita ali sem ambiguidade.
    user = quote(conn.username or "", safe=_USERINFO_SAFE)
    secret = quote(password or "", safe=_USERINFO_SAFE + ":")
    database = quote(conn.database or "", safe=_USERINFO_SAFE)
    return f"{scheme}://{user}:{secret}@{conn.host}:{conn.port}/{database}{_tls_query(conn)}"


TLS_MODES = ("disable", "require", "verify-full")


def _tls_query(conn: DbConnection) -> str:
    """Parâmetros de TLS do DSN, lidos pelos proxies do sidecar (`upstream_tls`). Sem TLS não
    acrescenta nada, e o DSN fica igual ao de sempre."""
    mode = conn.tls_mode or "disable"
    if mode == "disable":
        return ""
    query = f"?sslmode={mode}"
    if mode == "verify-full" and conn.tls_ca:
        query += "&sslrootcert_b64=" + base64.urlsafe_b64encode(conn.tls_ca.encode()).decode().rstrip("=")
    return query


def _clean_tls(kind: str, tls_mode: str | None, tls_ca: str | None) -> tuple[str, str | None]:
    """Valida o modo e a CA. BigQuery é sempre HTTPS: os campos não se aplicam."""
    if kind == "bigquery":
        return "disable", None
    mode = (tls_mode or "disable").strip()
    if mode not in TLS_MODES:
        raise ValueError("modo de TLS inválido")
    ca = (tls_ca or "").strip()
    if mode != "verify-full" or not ca:
        return mode, None
    try:
        ssl.create_default_context(cadata=ca)
    except (ssl.SSLError, ValueError, TypeError):
        raise ValueError("o certificado da CA não é um PEM válido") from None
    return mode, ca + "\n"


def _tls_context(tls_mode: str, tls_ca: str | None) -> ssl.SSLContext | None:
    """Mesmas regras do proxy do sidecar, para o teste valer o que o sistema vai encontrar."""
    if tls_mode == "disable":
        return None
    if tls_mode == "require":
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    else:
        ctx = ssl.create_default_context(cadata=tls_ca or None)
        ctx.verify_flags &= ~ssl.VERIFY_X509_STRICT
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


class _CachingSha2Auth:
    """Autenticação `caching_sha2_password` (padrão do MySQL 8) sem TLS. No pymysql 1.2 a troca
    completa, com a senha cifrada pela chave RSA do servidor, termina sem devolver o pacote final
    e o laço do driver quebra. Como plugin, devolver `None` encerra o laço; uma recusa do servidor
    já levantou erro antes disso."""

    def __init__(self, connection) -> None:
        self._connection = connection

    def authenticate(self, packet):
        from pymysql import _auth

        return _auth.caching_sha2_password_auth(self._connection, packet)


def _mysql_tls_kwargs(tls_mode: str, tls_ca: str | None) -> dict:
    """Sem TLS é explícito: o driver, sozinho, usaria TLS quando o servidor oferece, e o teste
    passaria numa conexão que o proxy do sistema, em texto puro, não consegue abrir."""
    ctx = _tls_context(tls_mode, tls_ca)
    if ctx is None:
        return {"ssl_disabled": True, "auth_plugin_map": {"caching_sha2_password": _CachingSha2Auth}}
    return {"ssl": ctx}


@contextlib.contextmanager
def _pg_tls_kwargs(tls_mode: str, tls_ca: str | None):
    """Parâmetros do libpq para o modo. A CA precisa estar num arquivo: fica num temporário."""
    if tls_mode != "verify-full":
        yield {"sslmode": tls_mode}
    elif not tls_ca:
        yield {"sslmode": "verify-full", "sslrootcert": "system"}
    else:
        with tempfile.NamedTemporaryFile("w", suffix=".pem") as f:
            f.write(tls_ca)
            f.flush()
            yield {"sslmode": "verify-full", "sslrootcert": f.name}


def test_connection(kind: str, host: str, port: int, database: str, username: str, password: str,
                    tls_mode: str = "disable", tls_ca: str | None = None) -> None:
    """Levanta ConnectionFailed se não conectar; ok caso contrário."""
    if kind == "bigquery":
        _test_bigquery(host, database, password)
        return
    from ..net_guard import DestinationBlocked, check_destination

    if not _HOST_RE.fullmatch((host or "").strip()):
        raise ConnectionFailed("não foi possível conectar: o host deve ser um nome ou endereço IPv4, sem "
                               "usuário, porta ou caminho")
    try:
        check_destination(host, port)
    except DestinationBlocked as exc:
        raise ConnectionFailed(f"não foi possível conectar: {exc}") from None
    if kind == "mysql":
        _test_mysql(host, port, database, username, password, tls_mode, tls_ca)
    else:
        _test_postgres(host, port, database, username, password, tls_mode, tls_ca)


def _connection_failed(exc: Exception, password: str) -> ConnectionFailed:
    """Mensagem genérica para a tela; o detalhe do driver vai só para o log.

    O texto do driver traz o IP para o qual o nome resolveu e distingue porta fechada, serviço que
    não é banco e tempo esgotado: devolvido a quem cadastra a conexão, servia para mapear a rede
    interna a partir do portal (pentest A-12).
    """
    detail = str(exc).strip() or exc.__class__.__name__
    if password and password in detail:
        detail = detail.replace(password, "***")
    log.warning("teste de conexão falhou: %s", detail)
    return ConnectionFailed(
        "não foi possível conectar: confira host, porta, banco e se o portal alcança o servidor"
    )


def _test_postgres(host: str, port: int, database: str, username: str, password: str,
                   tls_mode: str = "disable", tls_ca: str | None = None, timeout: int = 5) -> None:
    try:
        with _pg_tls_kwargs(tls_mode, tls_ca) as tls, psycopg.connect(
            host=host, port=port, dbname=database, user=username, password=password,
            connect_timeout=timeout, **tls,
        ) as cx:
            with cx.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
    except psycopg.OperationalError as exc:
        raise _connection_failed(exc, password) from exc
    except psycopg.errors.AuthenticationFailed as exc:
        raise ConnectionFailed("credenciais recusadas pelo banco") from exc


def _test_bigquery(project: str, dataset: str, sa_json: str) -> None:
    """Valida o Service Account JSON e o acesso ao dataset (spec db-bigquery).

    O JSON é validado sempre, inclusive com o emulador (antes, no emulador ele nem era lido).
    O acesso é verificado com `get_dataset` em vez de uma query: confirma credencial, projeto e
    dataset sem custo de execução, e funciona no emulador do E2E — que não suporta
    INFORMATION_SCHEMA e devolvia `jobInternalError`, que o client tratava como recuperável e
    recriava o job indefinidamente."""
    import os

    try:
        info = json.loads(sa_json)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ConnectionFailed("Service Account JSON inválido") from exc
    if not isinstance(info, dict) or not info.get("client_email"):
        raise ConnectionFailed("Service Account JSON inválido")
    try:
        from google.cloud import bigquery
        if os.environ.get("BIGQUERY_EMULATOR_HOST"):
            import google.auth.credentials
            creds: object = google.auth.credentials.AnonymousCredentials()
        else:
            from google.oauth2 import service_account
            creds = service_account.Credentials.from_service_account_info(
                info, scopes=["https://www.googleapis.com/auth/bigquery.readonly"],
            )
        client = bigquery.Client(project=project, credentials=creds)
        client.get_dataset(f"{project}.{dataset}", timeout=15)
    except Exception as exc:
        raise ConnectionFailed(f"não foi possível conectar ao BigQuery: {exc.__class__.__name__}") from exc


def _test_mysql(host: str, port: int, database: str, username: str, password: str,
                tls_mode: str = "disable", tls_ca: str | None = None, timeout: int = 5) -> None:
    import pymysql
    try:
        cx = pymysql.connect(
            host=host, port=port, database=database, user=username, password=password,
            connect_timeout=timeout, **_mysql_tls_kwargs(tls_mode, tls_ca),
        )
        cx.close()
    except (pymysql.OperationalError, ssl.SSLError) as exc:
        raise _connection_failed(exc, password) from exc




def _extract_sa_email(sa_json: str) -> str:
    """Extrai client_email do Service Account JSON; retorna string vazia em caso de falha."""
    try:
        return json.loads(sa_json).get("client_email", "")
    except Exception:
        return ""


# --- Modos e alias (design D4, D5) ---------------------------------------------------------

_MODE_RANK = {mode: i for i, mode in enumerate(ACCESS_MODES)}
_ALIAS_RE = re.compile(r"^[A-Za-z0-9_-]{1,120}$")
MODE_LABELS = {
    "read_only": "Somente leitura",
    "read_write": "Leitura e escrita",
    "schema_admin": "Leitura, escrita e DDL",
}


def env_key(name: str) -> str:
    """Nome normalizado que vira o sufixo de `DATABASE_URL_<...>`."""
    return re.sub(r"[^A-Z0-9]", "_", name.upper())


def modes_for(kind: str) -> tuple[str, ...]:
    """Modos que fazem sentido para o tipo: BigQuery não tem `schema_admin` (spec db-bigquery)."""
    return ACCESS_MODES[:2] if kind == "bigquery" else ACCESS_MODES


def _check_mode(mode: str, kind: str) -> None:
    if mode not in ACCESS_MODES:
        raise InvalidMode(f"modo de acesso inválido: {mode}")
    if mode not in modes_for(kind):
        raise InvalidMode(f"o modo {mode} não se aplica a BigQuery")


def suggest_alias(name: str) -> str:
    """Alias sugerido a partir do nome no catálogo, já no formato aceito: sem acento, minúsculo,
    o resto vira hífen (`Estoque legado` -> `estoque-legado`)."""
    import unicodedata

    ascii_name = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9_-]+", "-", ascii_name.lower()).strip("-")
    return slug[:120] or "banco"


def _validate_alias(alias: str) -> str:
    clean = (alias or "").strip()
    if not _ALIAS_RE.match(clean):
        raise InvalidAlias("o alias aceita só letras, dígitos, hífen e sublinhado (até 120)")
    return clean


def _actor_fields(actor: User | None) -> dict:
    return {"actor_id": actor.id if actor else None, "actor_email": actor.email if actor else None}


def _require_catalog(actor: User | None) -> None:
    if actor is not None and not manages_catalog(actor):
        raise PermissionError("operação restrita a DB Managers e administradores")


def _require_granter(actor: User | None) -> None:
    """Autorizar mexe no que um sistema recebe: sem saber quem pede, é recusado."""
    if not manages_catalog(actor):
        raise PermissionError("operação restrita a DB Managers e administradores")


def _require_system_manager(actor: User | None, system: System) -> None:
    if not manages_system(actor, system):
        raise PermissionError("permissão insuficiente para gerenciar conexões deste sistema")


# --- Projeções (design D3, spec "Dados da conexão restritos a quem gere o catálogo") ---------

def _status_fields(c: DbConnection) -> dict:
    return {
        "status": c.status,
        "status_checked_at": c.status_checked_at.isoformat() if c.status_checked_at else None,
    }


def _catalog_view(c: DbConnection) -> dict:
    """Para quem gere o catálogo: endereço e usuário, nunca a senha."""
    return {
        "id": c.id,
        "name": c.name,
        "kind": c.kind,
        "host": c.host,
        "port": c.port,
        "database": c.database,
        "username": c.username,
        "tls_mode": c.tls_mode or "disable",
        "tls_ca": c.tls_ca or "",
        "description": c.description,
        **_status_fields(c),
    }


def _owner_view(g: DbConnectionGrant, c: DbConnection) -> dict:
    """Para quem gerencia o sistema: nada de host, porta, banco, usuário ou credencial."""
    return {
        "grant_id": g.id,
        "connection_id": c.id,
        "name": c.name,
        "description": c.description,
        "kind": c.kind,
        **_status_fields(c),
        "active": g.active,
        "alias": g.alias,
        "mode": g.mode,
        "schema_admin_since": g.schema_admin_since.isoformat() if g.active and g.schema_admin_since else None,
    }


# --- Catálogo -------------------------------------------------------------------------------

def list_catalog() -> list[dict]:
    """Todas as conexões do catálogo, com quantos sistemas as têm autorizadas e ativas."""
    with session_scope() as s:
        conns = s.execute(select(DbConnection).order_by(DbConnection.name)).scalars().all()
        grants = s.execute(select(DbConnectionGrant)).scalars().all()
        out = []
        for c in conns:
            mine = [g for g in grants if g.connection_id == c.id]
            out.append({
                **_catalog_view(c),
                "granted_count": len(mine),
                "active_count": sum(1 for g in mine if g.active),
            })
        return out


def get_catalog_connection(connection_id: str) -> dict:
    with session_scope() as s:
        conn = s.get(DbConnection, connection_id)
        if conn is None:
            raise NotFound("conexão não encontrada no catálogo")
        return _catalog_view(conn)


def create_connection(
    name: str, host: str, port: int, database: str, username: str, password: str,
    kind: str = "postgres", description: str | None = None, actor: User | None = None,
    tls_mode: str | None = None, tls_ca: str | None = None,
) -> dict:
    """Testa e cadastra no catálogo; a conexão nasce sem autorização para nenhum sistema."""
    _require_catalog(actor)
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("informe o nome da conexão")
    tls_mode, tls_ca = _clean_tls(kind, tls_mode, tls_ca)
    test_connection(kind, host, port, database, username, password, tls_mode, tls_ca)
    effective_username = _extract_sa_email(password) if kind == "bigquery" else username.strip()
    with session_scope() as s:
        if s.execute(select(DbConnection.id).where(DbConnection.name == clean_name)).scalar_one_or_none():
            raise NameTaken(f"já existe uma conexão chamada '{clean_name}' no catálogo")
        conn = DbConnection(
            name=clean_name,
            kind=kind,
            host=host.strip(),
            port=port,
            database=database.strip(),
            username=effective_username,
            password_encrypted=encrypt_secret(password),
            tls_mode=tls_mode,
            tls_ca=tls_ca,
            description=description.strip() if description else None,
        )
        s.add(conn)
        s.flush()
        view = _catalog_view(conn)
    log.info("conexão cadastrada no catálogo: nome=%s host=%s db=%s", view["name"], view["host"], view["database"])
    audit.record(
        **_actor_fields(actor), action="conn.create", resource_type="connection", resource_id=view["id"],
        details={"name": view["name"], "kind": kind, "tls_mode": tls_mode},
    )
    return view


def connection_systems(connection_id: str) -> list[dict]:
    """Sistemas com autorização para a conexão (para confirmações de edição e exclusão)."""
    with session_scope() as s:
        rows = s.execute(
            select(DbConnectionGrant, System)
            .join(System, System.id == DbConnectionGrant.system_id)
            .where(DbConnectionGrant.connection_id == connection_id)
            .order_by(System.slug)
        ).all()
        return [
            {"system_id": sys_.id, "slug": sys_.slug, "name": sys_.name, "active": g.active, "alias": g.alias}
            for g, sys_ in rows
        ]


def update_connection(
    connection_id: str, name: str, host: str, port: int, database: str, username: str,
    password: str | None = None, description: str | None = None, actor: User | None = None,
    tls_mode: str | None = None, tls_ca: str | None = None,
) -> dict:
    """Edita uma conexão do catálogo. Senha vazia mantém a atual, e `tls_mode=None` mantém o TLS.
    Endereço, credencial ou TLS novos são testados antes de salvar e passam a valer na hora em
    todo sistema onde a conexão está ativa. O tipo não muda (D3)."""
    _require_catalog(actor)
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("informe o nome da conexão")
    with session_scope() as s:
        conn = s.get(DbConnection, connection_id)
        if conn is None:
            raise NotFound("conexão não encontrada no catálogo")
        kind = conn.kind
        current_password = decrypt_secret(conn.password_encrypted)
        before = (conn.host, conn.port, conn.database, conn.username, conn.description)
        tls_before = (conn.tls_mode or "disable", conn.tls_ca)
    new_tls = tls_before if tls_mode is None else _clean_tls(kind, tls_mode, tls_ca)
    new_host, new_db = host.strip(), database.strip()
    effective_password = password if password else current_password
    effective_username = _extract_sa_email(effective_password) if kind == "bigquery" else username.strip()
    address_changed = (
        bool(password) or (new_host, port, new_db, effective_username) != before[:4] or new_tls != tls_before
    )
    new_description = description.strip() if description else None
    if address_changed:
        test_connection(kind, new_host, port, new_db, username, effective_password, *new_tls)
    with session_scope() as s:
        conflict = s.execute(
            select(DbConnection.id).where(DbConnection.name == clean_name, DbConnection.id != connection_id)
        ).scalar_one_or_none()
        if conflict is not None:
            raise NameTaken(f"já existe uma conexão chamada '{clean_name}' no catálogo")
        conn = s.get(DbConnection, connection_id)
        assert conn is not None
        conn.name = clean_name
        conn.host = new_host
        conn.port = port
        conn.database = new_db
        conn.username = effective_username
        if password:
            conn.password_encrypted = encrypt_secret(password)
        conn.tls_mode, conn.tls_ca = new_tls
        conn.description = new_description
        view = _catalog_view(conn)
    log.info("conexão do catálogo atualizada: id=%s", connection_id)
    audit.record(
        **_actor_fields(actor), action="conn.update", resource_type="connection", resource_id=connection_id,
        details={"name": clean_name, "address_changed": address_changed, "password_changed": bool(password),
                 "tls_mode": new_tls[0]},
    )
    # O que o container recebe muda com endereço/credencial e com a descrição (rótulo da
    # ferramenta do agente); renomear no catálogo não muda nada (D7).
    if address_changed or new_description != before[4]:
        _refresh_systems(_active_system_ids(connection_id))
    return view


def delete_connection(connection_id: str, actor: User | None = None, confirmed: bool = False) -> dict:
    """Exclui do catálogo. Com autorizações, exige confirmação e revoga todas na hora.

    Devolve `{"systems": [...], "rotate_key": bool}` — `rotate_key` avisa que, num BigQuery que
    estava ativo, a chave já entregue só é invalidada ao ser rotacionada no GCP."""
    _require_catalog(actor)
    affected = connection_systems(connection_id)
    if affected and not confirmed:
        raise NeedsConfirmation("a conexão está autorizada para sistemas; confirme a exclusão", affected)
    with session_scope() as s:
        conn = s.get(DbConnection, connection_id)
        if conn is None:
            raise NotFound("conexão não encontrada no catálogo")
        name, kind = conn.name, conn.kind
        grants = s.execute(
            select(DbConnectionGrant).where(DbConnectionGrant.connection_id == connection_id)
        ).scalars().all()
        active_ids = [g.system_id for g in grants if g.active]
        for g in grants:
            if g.active:
                _notice(s, g.system_id, "connection_deleted", name, g.alias,
                        "a conexão foi excluída do catálogo e deixou de ser entregue ao sistema", actor)
            s.delete(g)
        s.flush()
        s.delete(conn)
    log.info("conexão excluída do catálogo: id=%s", connection_id)
    audit.record(
        **_actor_fields(actor), action="conn.delete", resource_type="connection", resource_id=connection_id,
        details={"name": name, "systems": [a["slug"] for a in affected]},
    )
    for a in affected:
        audit.record(
            **_actor_fields(actor), action="conn.revoke", resource_type="connection", resource_id=connection_id,
            system_id=a["system_id"], details={"name": name, "alias": a["alias"], "reason": "connection_deleted"},
        )
    _refresh_systems(active_ids)
    return {"systems": affected, "rotate_key": kind == "bigquery" and bool(active_ids)}


# --- Autorização (quem gere o catálogo) -----------------------------------------------------

def list_systems_for_grant() -> list[dict]:
    """Todos os sistemas, só com nome, slug e dono — o que basta para escolher (spec "Sistemas
    visíveis ao autorizar"). Não concede acesso a nada do sistema."""
    with session_scope() as s:
        rows = s.execute(
            select(System, User.email).join(User, User.id == System.owner_id).order_by(System.slug)
        ).all()
        return [{"id": sys_.id, "slug": sys_.slug, "name": sys_.name, "owner_email": email} for sys_, email in rows]


def _repeated_alias_ids(s, system_ids: list[str]) -> set[str]:
    """Autorizações cujo alias gera a mesma variável de outra do mesmo sistema (só as anteriores ao
    alias na autorização podem estar assim)."""
    seen: dict[tuple[str, str], list[str]] = {}
    for gid, sid, key in s.execute(
        select(DbConnectionGrant.id, DbConnectionGrant.system_id, DbConnectionGrant.alias_key)
        .where(DbConnectionGrant.system_id.in_(system_ids), DbConnectionGrant.alias_key.is_not(None))
    ):
        seen.setdefault((sid, key), []).append(gid)
    return {gid for ids in seen.values() if len(ids) > 1 for gid in ids}


def list_grants(connection_id: str) -> list[dict]:
    """Autorizações de uma conexão, para a página do catálogo."""
    with session_scope() as s:
        rows = s.execute(
            select(DbConnectionGrant, System, User.email)
            .join(System, System.id == DbConnectionGrant.system_id)
            .join(User, User.id == System.owner_id)
            .where(DbConnectionGrant.connection_id == connection_id)
            .order_by(System.slug)
        ).all()
        repeated = _repeated_alias_ids(s, [g.system_id for g, _, _ in rows])
        return [
            {
                "grant_id": g.id, "system_id": sys_.id, "slug": sys_.slug, "system_name": sys_.name,
                "owner_email": email, "active": g.active, "alias": g.alias, "mode": g.mode,
                "repeated_alias": g.id in repeated,
                "schema_admin_since": g.schema_admin_since.isoformat() if g.active and g.schema_admin_since else None,
                "granted_by_email": g.granted_by_email,
            }
            for g, sys_, email in rows
        ]


def _other_systems(s, connection_id: str, system_id: str) -> list[dict]:
    rows = s.execute(
        select(System.id, System.slug, System.name)
        .join(DbConnectionGrant, DbConnectionGrant.system_id == System.id)
        .where(DbConnectionGrant.connection_id == connection_id, System.id != system_id)
        .order_by(System.slug)
    ).all()
    return [{"system_id": sid, "slug": slug, "name": name} for sid, slug, name in rows]


def _confirm_schema_admin(s, connection_id: str, system_id: str, mode: str, confirmed: bool) -> None:
    if mode != "schema_admin" or confirmed:
        return
    others = _other_systems(s, connection_id, system_id)
    if others:
        raise NeedsConfirmation(
            "a mesma conexão está autorizada para outros sistemas; uma DDL deste sistema pode afetá-los",
            others,
        )


def _alias_in_use(s, system_id: str, key: str, *, exclude: str | None = None, only_active: bool = False) -> bool:
    q = select(DbConnectionGrant.id).where(
        DbConnectionGrant.system_id == system_id, DbConnectionGrant.alias_key == key,
    )
    if exclude is not None:
        q = q.where(DbConnectionGrant.id != exclude)
    if only_active:
        q = q.where(DbConnectionGrant.active.is_(True))
    return s.execute(q.limit(1)).first() is not None


def _free_alias(s, system_id: str, alias: str, exclude: str | None = None) -> str:
    """Alias validado e livre no sistema; levanta `InvalidAlias` ou `AliasTaken`."""
    clean = _validate_alias(alias)
    if _alias_in_use(s, system_id, env_key(clean), exclude=exclude):
        raise AliasTaken(f"outra conexão deste sistema já usa o alias '{clean}' (ou gera a mesma variável)")
    return clean


def suggest_alias_for(connection_id: str, system_id: str) -> str:
    """Alias sugerido ao autorizar a conexão para o sistema, com sufixo se o nome já estiver em uso."""
    with session_scope() as s:
        conn = s.get(DbConnection, connection_id)
        if conn is None:
            raise NotFound("conexão não encontrada no catálogo")
        base = alias = suggest_alias(conn.name)
        n = 2
        while _alias_in_use(s, system_id, env_key(alias)):
            alias = f"{base[:115]}-{n}"
            n += 1
        return alias


def grant_connection(
    connection_id: str, system_id: str, alias: str, mode: str = "read_write", actor: User | None = None,
    confirmed: bool = False,
) -> dict:
    """Autoriza a conexão para o sistema com alias e modo. A conexão nasce desligada."""
    _require_granter(actor)
    with session_scope() as s:
        conn = s.get(DbConnection, connection_id)
        system = s.get(System, system_id)
        if conn is None or system is None:
            raise NotFound("conexão ou sistema não encontrado")
        _check_mode(mode, conn.kind)
        exists = s.execute(
            select(DbConnectionGrant.id).where(
                DbConnectionGrant.connection_id == connection_id, DbConnectionGrant.system_id == system_id
            )
        ).scalar_one_or_none()
        if exists is not None:
            raise GrantExists(f"a conexão já está autorizada para o sistema {system.slug}")
        clean = _free_alias(s, system_id, alias)
        _confirm_schema_admin(s, connection_id, system_id, mode, confirmed)
        grant = DbConnectionGrant(
            connection_id=connection_id, system_id=system_id, active=False, alias=clean,
            alias_key=env_key(clean), mode=mode, max_mode=mode, granted_by_email=actor.email,
        )
        s.add(grant)
        s.flush()
        grant_id, conn_name = grant.id, conn.name
    audit.record(
        **_actor_fields(actor), action="conn.grant", resource_type="connection", resource_id=connection_id,
        system_id=system_id, details={"name": conn_name, "alias": clean, "mode": mode},
    )
    return {"grant_id": grant_id, "alias": clean}


def _notice(s, system_id: str, kind: str, connection_name: str, alias: str | None, detail: str,
            actor: User | None) -> None:
    s.add(SystemConnectionNotice(
        system_id=system_id, kind=kind, connection_name=connection_name, alias=alias, detail=detail,
        actor_email=actor.email if actor else None,
    ))


def revoke_grant(grant_id: str, actor: User | None = None) -> dict:
    """Revoga na hora. Se estava ativa, o sistema é reprovisionado e o dono recebe um aviso.
    Devolve `{"rotate_key": bool}` (BigQuery que estava ativo)."""
    _require_granter(actor)
    with session_scope() as s:
        grant = s.get(DbConnectionGrant, grant_id)
        if grant is None:
            raise NotFound("autorização não encontrada")
        conn = s.get(DbConnection, grant.connection_id)
        was_active, system_id, alias = grant.active, grant.system_id, grant.alias
        conn_id, conn_name, kind = conn.id, conn.name, conn.kind
        if was_active:
            _notice(s, system_id, "revoked", conn_name, alias,
                    "a autorização foi revogada e a conexão deixou de ser entregue ao sistema", actor)
        s.delete(grant)
    audit.record(
        **_actor_fields(actor), action="conn.revoke", resource_type="connection", resource_id=conn_id,
        system_id=system_id, details={"name": conn_name, "alias": alias, "was_active": was_active},
    )
    if was_active:
        _refresh_systems([system_id])
    return {"rotate_key": kind == "bigquery" and was_active}


def set_alias(grant_id: str, alias: str, actor: User | None = None) -> str:
    """Muda o alias de uma autorização desligada: ligada, a app já usa a variável com esse nome."""
    _require_granter(actor)
    with session_scope() as s:
        grant = s.get(DbConnectionGrant, grant_id)
        if grant is None:
            raise NotFound("autorização não encontrada")
        if grant.active:
            raise InvalidAlias("o alias não muda enquanto a conexão estiver ligada no sistema")
        clean, old = _free_alias(s, grant.system_id, alias, exclude=grant_id), grant.alias
        if clean == old:
            return clean
        grant.alias, grant.alias_key = clean, env_key(clean)
        system_id, conn = grant.system_id, s.get(DbConnection, grant.connection_id)
        conn_id, conn_name = conn.id, conn.name
    audit.record(
        **_actor_fields(actor), action="conn.alias", resource_type="connection", resource_id=conn_id,
        system_id=system_id, details={"name": conn_name, "old": old, "new": clean},
    )
    return clean


def set_mode(grant_id: str, mode: str, actor: User | None = None, confirmed: bool = False) -> dict:
    """Muda o modo da autorização. Com a conexão ligada vale na hora para o agente e a app, sem
    depender do dono, que recebe um aviso quando o acesso diminui. Devolve `{"applied": bool}`."""
    _require_granter(actor)
    with session_scope() as s:
        grant = s.get(DbConnectionGrant, grant_id)
        if grant is None:
            raise NotFound("autorização não encontrada")
        conn = s.get(DbConnection, grant.connection_id)
        _check_mode(mode, conn.kind)
        old = grant.mode
        if old == mode:
            return {"applied": False}
        _confirm_schema_admin(s, grant.connection_id, grant.system_id, mode, confirmed)
        _apply_mode(grant, mode)
        active = grant.active
        if active and _MODE_RANK[mode] < _MODE_RANK[old]:
            _notice(s, grant.system_id, "mode_lowered", conn.name, grant.alias,
                    f"o modo de acesso caiu de {MODE_LABELS[old]} para {MODE_LABELS[mode]}", actor)
        system_id, alias, conn_id, conn_name = grant.system_id, grant.alias, conn.id, conn.name
    audit.record(
        **_actor_fields(actor), action="conn.mode", resource_type="connection", resource_id=conn_id,
        system_id=system_id, details={"name": conn_name, "alias": alias, "old": old, "new": mode},
    )
    if active:
        _refresh_systems([system_id])
    return {"applied": active}


# --- Ativação (quem gerencia o sistema) -----------------------------------------------------

def list_system_connections(system_id: str) -> list[dict]:
    """Conexões autorizadas para o sistema, na projeção do dono."""
    with session_scope() as s:
        rows = s.execute(
            select(DbConnectionGrant, DbConnection)
            .join(DbConnection, DbConnection.id == DbConnectionGrant.connection_id)
            .where(DbConnectionGrant.system_id == system_id)
            .order_by(DbConnection.name)
        ).all()
        return [_owner_view(g, c) for g, c in rows]


def _load_grant(s, system: System, grant_id: str) -> tuple[DbConnectionGrant, DbConnection]:
    grant = s.get(DbConnectionGrant, grant_id)
    if grant is None or grant.system_id != system.id:
        raise NotFound("conexão não autorizada para este sistema")
    return grant, s.get(DbConnection, grant.connection_id)


def _apply_mode(grant: DbConnectionGrant, mode: str) -> None:
    """Grava o modo; `schema_admin_since` marca desde quando a DDL está em vigor, então só existe
    com a conexão ligada."""
    grant.mode = grant.max_mode = mode
    if mode != "schema_admin" or not grant.active:
        grant.schema_admin_since = None
    elif grant.schema_admin_since is None:
        grant.schema_admin_since = utcnow()


def activate(system: System, grant_id: str, actor: User | None = None) -> dict:
    """Liga a conexão com o alias e o modo da autorização."""
    _require_system_manager(actor, system)
    with session_scope() as s:
        grant, conn = _load_grant(s, system, grant_id)
        alias, mode, conn_id = grant.alias, grant.mode, conn.id
        if grant.active:
            return {"alias": alias, "mode": mode}
        if _alias_in_use(s, system.id, grant.alias_key, exclude=grant_id, only_active=True):
            raise AliasTaken(
                f"outro banco ligado nesta app já usa o alias '{alias}'; "
                "fale com quem gere os bancos de dados para mudar um dos dois"
            )
        grant.active = True
        _apply_mode(grant, mode)
    audit.record(
        **_actor_fields(actor), action="conn.activate", resource_type="connection", resource_id=conn_id,
        system_id=system.id, details={"alias": alias, "mode": mode},
    )
    _refresh_systems([system.id])
    return {"alias": alias, "mode": mode}


def deactivate(system: System, grant_id: str, actor: User | None = None) -> None:
    _require_system_manager(actor, system)
    with session_scope() as s:
        grant, conn = _load_grant(s, system, grant_id)
        if not grant.active:
            return
        grant.active = False
        grant.schema_admin_since = None
        alias, conn_id = grant.alias, conn.id
    audit.record(
        **_actor_fields(actor), action="conn.deactivate", resource_type="connection", resource_id=conn_id,
        system_id=system.id, details={"alias": alias},
    )
    _refresh_systems([system.id])


def list_notices(system_id: str) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(
            select(SystemConnectionNotice)
            .where(SystemConnectionNotice.system_id == system_id, SystemConnectionNotice.dismissed_at.is_(None))
            .order_by(SystemConnectionNotice.created_at.desc())
        ).scalars().all()
        return [
            {"id": n.id, "kind": n.kind, "connection_name": n.connection_name, "alias": n.alias,
             "detail": n.detail, "actor_email": n.actor_email, "created_at": n.created_at.isoformat()}
            for n in rows
        ]


def dismiss_notice(system: System, notice_id: str, actor: User | None = None) -> None:
    _require_system_manager(actor, system)
    with session_scope() as s:
        notice = s.get(SystemConnectionNotice, notice_id)
        if notice is None or notice.system_id != system.id:
            raise NotFound("aviso não encontrado")
        notice.dismissed_at = utcnow()


# --- Conexões vigentes (design D6): o único leitor usado pelo provisionamento ----------------

@dataclass(frozen=True)
class ActiveConnection:
    """Uma conexão ativa num sistema: o que o provisionamento entrega ao agente e à app."""

    connection_id: str
    alias: str
    mode: str
    kind: str
    host: str
    port: int
    database: str
    username: str
    description: str | None

    @property
    def env_name(self) -> str:
        return env_key(self.alias)


def active_connections(system_id: str) -> list[ActiveConnection]:
    """Conexões ativas do sistema, na ordem em que foram autorizadas (estável entre chamadas)."""
    with session_scope() as s:
        rows = s.execute(
            select(DbConnectionGrant, DbConnection)
            .join(DbConnection, DbConnection.id == DbConnectionGrant.connection_id)
            .where(DbConnectionGrant.system_id == system_id, DbConnectionGrant.active.is_(True))
            .order_by(DbConnectionGrant.created_at, DbConnectionGrant.id)
        ).all()
        return [
            ActiveConnection(
                connection_id=c.id, alias=g.alias or c.name, mode=g.mode, kind=c.kind, host=c.host,
                port=c.port, database=c.database, username=c.username, description=c.description,
            )
            for g, c in rows
        ]


_KIND_LABELS = {"postgres": "PostgreSQL", "mysql": "MySQL", "bigquery": "BigQuery"}
_MODE_ALLOWS = {
    "read_only": "somente-leitura: só `read_query`, `list_tables` e `describe_table`; toda escrita é recusada",
    "read_write": (
        "leitura e escrita: `execute_sql` aceita INSERT, UPDATE/DELETE por chave (`id`, `*_id`) e DDL que só "
        "acrescenta (CREATE TABLE/SCHEMA/INDEX/VIEW/SEQUENCE, ALTER TABLE … ADD COLUMN); DROP, TRUNCATE, "
        "alterar/remover coluna e DELETE/UPDATE em massa exigem o modo \"DDL liberada\""
    ),
    "schema_admin": "DDL liberada: `execute_sql` aceita qualquer DDL e DML, inclusive DROP e DELETE em massa",
}


def connections_agents_md_section(system_id: str) -> str:
    """Seção do AGENTS.md com as conexões de banco ativas do sistema (change
    agent-db-access-via-mcp-only, D9): alias, tipo, modo e o que o modo permite, e a regra de
    acessar dados só pelas ferramentas MCP. Nunca leva endereço nem credencial."""
    lines = ["", "## Bancos de dados deste sistema (acesso do agente)"]
    active = active_connections(system_id)
    if not active:
        lines += [
            "- Nenhum banco de dados está disponível para este sistema. Para ler ou gravar dados, peça ao",
            "  dono do sistema para ativar uma conexão na página do sistema no portal.",
            "",
        ]
        return "\n".join(lines) + "\n"
    lines += [
        "- O acesso do agente aos dados é SÓ pelas ferramentas MCP de cada conexão: `list_tables`,",
        "  `describe_table`, `read_query` (leitura) e `execute_sql` (escrita e DDL).",
        "- `psql`, `mysql`, scripts Python e drivers no bash NÃO alcançam o banco: a rede do agente só",
        "  libera o MCP. Não tente contornar; use `execute_sql`.",
        "- A app gerada continua usando `DATABASE_URL_<ALIAS>` pela camada dbgate (seção \"Acesso a dados\").",
        "",
    ]
    for conn in active:
        desc = f" — {conn.description}" if conn.description else ""
        kind = _KIND_LABELS.get(conn.kind, conn.kind)
        allows = _MODE_ALLOWS.get(conn.mode, conn.mode)
        lines.append(f"- `{conn.alias}` ({kind}){desc}. Modo {allows}.")
    bigquery = [c.alias for c in active if c.kind == "bigquery"]
    if bigquery:
        lines += ["", *_bigquery_app_lines(bigquery)]
    return "\n".join(lines) + "\n"


def _bigquery_app_lines(aliases: list[str]) -> list[str]:
    """Como a app gerada usa BigQuery (change bigquery-credential-out-of-app, D4/D5/D8)."""
    names = ", ".join(f"`{a}`" for a in aliases)
    return [
        f"### BigQuery na app ({names})",
        "- A app NÃO tem a chave da Service Account. Ela recebe `DATABASE_URL_<ALIAS>` sem credencial e",
        "  `BIGQUERY_ENDPOINT_<ALIAS>`, um gateway local que autoriza cada requisição.",
        "- Use SEMPRE o helper `portal_templates/bigquery_client.py` (copie para a app):",
        "  `bigquery_client(\"<alias>\")` devolve o `google.cloud.bigquery.Client`; `bigquery_engine(\"<alias>\")`,",
        "  o engine SQLAlchemy. Tabelas sem projeto/dataset resolvem para o dataset da conexão.",
        "- Dependências no venv da app: `uv add google-cloud-bigquery sqlalchemy-bigquery`.",
        "- Não use `credentials_base64`, `GOOGLE_APPLICATION_CREDENTIALS` nem `google-cloud-bigquery-storage`;",
        "  em `to_dataframe()`/`to_arrow()` passe `create_bqstorage_client=False`.",
        "- Em modo somente-leitura, a escrita da app também é recusada pelo BigQuery.",
        "- App feita antes deste formato (cliente montado com `credentials_base64`) não conecta mais:",
        "  ao editá-la, troque a criação do cliente pelo helper.",
    ]


def _active_system_ids(connection_id: str) -> list[str]:
    with session_scope() as s:
        return list(s.execute(
            select(DbConnectionGrant.system_id).where(
                DbConnectionGrant.connection_id == connection_id, DbConnectionGrant.active.is_(True)
            )
        ).scalars())


# --- Saúde (design D11) ----------------------------------------------------------------------

def list_degraded_connections() -> list[dict]:
    """Conexões degradadas do catálogo, com os sistemas para os quais estão autorizadas."""
    with session_scope() as s:
        conns = s.execute(
            select(DbConnection).where(DbConnection.status == "degraded").order_by(DbConnection.name)
        ).scalars().all()
        views = [_catalog_view(c) for c in conns]
    for view in views:
        view["systems"] = connection_systems(view["id"])
    return views


def check_all_connections_health() -> None:
    """Uma checagem por conexão do catálogo, autorizada ou não; erros por conexão não param a passada."""
    with session_scope() as s:
        ids = list(s.execute(select(DbConnection.id)).scalars())
    for conn_id in ids:
        try:
            check_connection_health(conn_id)
        except Exception:  # noqa: BLE001
            log.exception("health check falhou para conexão %s", conn_id)


def check_connection_health(conn_id: str) -> None:
    """Testa a conexão com timeout de 2s e atualiza status; nunca levanta exceção."""
    with session_scope() as s:
        conn = s.get(DbConnection, conn_id)
        if conn is None:
            return
        kind = conn.kind
        host = conn.host
        port = conn.port
        database = conn.database
        username = conn.username
        password_encrypted = conn.password_encrypted
        tls = (conn.tls_mode or "disable", conn.tls_ca)

    new_status = "unknown"
    try:
        secret = decrypt_secret(password_encrypted)
    except InvalidToken:
        # Cifrada com outra chave (APPAIFORGE_SECRET_KEY trocada) ou corrompida: sem a senha, a
        # conexão não tem como ser usada. Uma linha de aviso por checagem, sem traceback.
        log.warning("conexão %s: credencial não decifra com a chave atual; marcada como degradada", conn_id)
        new_status = "degraded"
    else:
        try:
            _test_connection_2s(kind, host, port, database, username, secret, *tls)
            new_status = "healthy"
        except Exception:
            new_status = "degraded"

    with session_scope() as s:
        conn = s.get(DbConnection, conn_id)
        if conn is not None:
            conn.status = new_status
            conn.status_checked_at = utcnow()


def _test_connection_2s(kind: str, host: str, port: int, database: str, username: str, password: str,
                        tls_mode: str = "disable", tls_ca: str | None = None) -> None:
    """Como test_connection mas com timeout de 2s."""
    if kind == "bigquery":
        _test_bigquery(host, database, password)
    elif kind == "mysql":
        import pymysql
        cx = pymysql.connect(
            host=host, port=port, database=database, user=username, password=password,
            connect_timeout=2, **_mysql_tls_kwargs(tls_mode, tls_ca),
        )
        cx.close()
    else:
        with _pg_tls_kwargs(tls_mode, tls_ca) as tls, psycopg.connect(
            host=host, port=port, dbname=database, user=username, password=password,
            connect_timeout=2, **tls,
        ) as cx:
            with cx.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()


def get_connection_secret(connection_id: str) -> tuple[DbConnection, str]:
    """Uso interno do provisionamento (env do container); nunca expor à UI."""
    with session_scope() as s:
        conn = s.get(DbConnection, connection_id)
        assert conn is not None
        secret = decrypt_secret(conn.password_encrypted)
        s.expunge(conn)
        return conn, secret


# --- Reprovisionamento (design D7) -----------------------------------------------------------

def _refresh_systems(system_ids: list[str]) -> None:
    """Reaplica as conexões vigentes aos sistemas, em sequência, fora do request."""
    import threading

    from .systems import get_system

    systems = [sys_ for sys_ in (get_system(sid) for sid in dict.fromkeys(system_ids)) if sys_ is not None]
    if not systems:
        return

    def work() -> None:
        from ..provisioning import refresh_connections

        for system in systems:
            try:
                refresh_connections(system)
            except Exception:
                log.exception("não foi possível aplicar conexões ao container de %s", system.slug)

    name = f"refresh-conn-{systems[0].slug}" if len(systems) == 1 else f"refresh-conn-{len(systems)}-sistemas"
    threading.Thread(target=work, daemon=True, name=name).start()
