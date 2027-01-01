"""Conftest global dos testes do portal.

Banco de testes: cada sessão sobe um Postgres efêmero via testcontainers
uma única vez e aponta APPAIFORGE_DATABASE_URL para ele (tabelas esvaziadas a cada teste pelo
fixture `clean_db`).
"""

import functools
import os

import pytest

os.environ.setdefault("APPAIFORGE_SECRET_KEY", "test-secret-key")
# os bancos e o GitLab dos testes rodam em 127.0.0.1; o filtro de destinos é testado à parte
os.environ.setdefault("APPAIFORGE_DESTINATION_ALLOW_LOOPBACK", "true")

# O custo real do scrypt (~0,5 s e 128 MiB por senha) tornaria a suíte lenta à toa; o custo de
# produção é conferido em test_security.py.
from appaiforge import security as _security  # noqa: E402

if not hasattr(_security, "PRODUCTION_SCRYPT_N"):  # o conftest pode ser importado mais de uma vez
    _security.PRODUCTION_SCRYPT_N = _security._SCRYPT_N
    _security._SCRYPT_N = 2**10

_PARALLEL_DIRS = ("tests/unit", "tests/bdd")


def pytest_xdist_auto_num_workers(config):
    """Quantos processos o `-n auto` do `addopts` (pyproject.toml) abre.

    Só distribui quando cada caminho pedido é uma pasta dentro de `tests/unit` ou `tests/bdd`: aí cada
    processo sobe o seu Postgres e os testes não disputam nada. Nos outros casos devolve 0 e a
    rodada é em série: integração e E2E criam containers, Pods e stacks com nomes fixos; a suíte
    inteira (sem caminho) inclui essas pastas; e um arquivo ou teste avulso não compensa subir um
    Postgres por núcleo. `-n <número>` na linha de comando continua valendo por cima disso."""
    root = config.rootpath
    allowed = [root / d for d in _PARALLEL_DIRS]
    for arg in config.args:
        path = (config.invocation_params.dir / arg.split("::", 1)[0]).resolve()
        if not path.is_dir() or not any(path == a or a in path.parents for a in allowed):
            return 0
    return None  # segue a contagem padrão do xdist (núcleos, ou PYTEST_XDIST_AUTO_NUM_WORKERS)


# Durabilidade não importa num banco descartável: sem fsync, cada commit dos testes e a limpeza
# entre eles ficam bem mais baratos.
_PG_COMMAND = "postgres -c fsync=off -c synchronous_commit=off -c full_page_writes=off"

# Threads daemon que o portal dispara fora do request e que tocam o banco. Uma que sobra de um teste
# consultava as tabelas depois de o teste seguinte apagá-las (`relation "agent_runs" does not exist`
# em PytestUnhandledThreadExceptionWarning) e poderia gravar no banco do teste seguinte.
_BACKGROUND_THREAD_PREFIXES = (
    "agent-", "provision-", "refresh-provider-", "refresh-conn-", "refresh-httpsproxy-", "deploy-hook-",
)
_BACKGROUND_THREAD_WAIT = 10.0


@functools.lru_cache
def ca_pem(name: str) -> str:
    """Certificado de CA de verdade, em PEM; o mesmo nome devolve o mesmo certificado."""
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now, key = datetime.datetime.now(datetime.timezone.utc), ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=1))
            .not_valid_after(now + datetime.timedelta(hours=2))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.PEM).decode()


@pytest.fixture(scope="session")
def database_url():
    from testcontainers.community.postgres import PostgresContainer

    container = PostgresContainer("postgres:16-alpine").with_command(_PG_COMMAND)
    with container as pg:
        url = pg.get_connection_url(driver="psycopg")
        os.environ["APPAIFORGE_DATABASE_URL"] = url
        from appaiforge.config import get_settings

        get_settings.cache_clear()
        from appaiforge import db as app_db

        app_db.reset_engine()
        yield url
    os.environ.pop("APPAIFORGE_DATABASE_URL", None)


def _wait_background_threads() -> None:
    """Espera as threads de fundo que o teste anterior deixou rodando, até um limite comum."""
    import threading
    import time

    deadline = time.monotonic() + _BACKGROUND_THREAD_WAIT
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and thread.name.startswith(_BACKGROUND_THREAD_PREFIXES):
            thread.join(max(0.0, deadline - time.monotonic()))


def _flush_telemetry() -> None:
    """Esvazia a fila dos `BatchSpanProcessor` do portal antes da limpeza.

    O `_PostgresSpanExporter` (appaiforge/telemetry.py) grava em `agent_telemetry_spans` a partir da
    thread `OtelBatchSpanRecordProcessor`, segundos depois do fim do span. Se essa gravação cai entre
    o `DELETE` dos spans e o de `agent_runs`, a FK recusa o segundo. `force_flush()` exporta na
    thread atual o que está na fila e, por usar a mesma trava da thread do batch, também espera uma
    exportação que já esteja em curso. Sem `telemetry.configure()` no processo, o provider global é
    o proxy do OTel, sem `force_flush` e sem nada a exportar."""
    from opentelemetry import trace

    force_flush = getattr(trace.get_tracer_provider(), "force_flush", None)
    if force_flush is not None:
        force_flush()


def _reset_database() -> None:
    """Apaga as linhas de todas as tabelas (ver `clean_db`)."""
    from sqlalchemy import text

    from appaiforge.db import get_engine, reset_engine
    from appaiforge.installation import reset_cache
    from appaiforge.models import Base

    _wait_background_threads()  # primeiro: são elas que encerram os spans das runs
    _flush_telemetry()
    reset_engine()
    reset_cache()
    engine = get_engine()
    tables = Base.metadata.sorted_tables
    with engine.begin() as cx:
        existing = set(cx.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")).scalars())
        if existing == {t.name for t in tables}:
            for table in reversed(tables):
                cx.execute(table.delete())
            quote = engine.dialect.identifier_preparer.quote
            for seq in cx.execute(text("SELECT sequencename FROM pg_sequences WHERE schemaname = 'public'")).scalars():
                cx.execute(text(f"ALTER SEQUENCE {quote(seq)} RESTART"))
            existing = None
    if existing is not None:
        with engine.begin() as cx:
            cx.execute(text("DROP SCHEMA public CASCADE"))
            cx.execute(text("CREATE SCHEMA public"))
        Base.metadata.create_all(engine)


@pytest.fixture()
def clean_db(database_url):
    """Banco vazio para cada teste.

    O schema é criado uma vez por processo e, a cada teste, as linhas são apagadas com um `DELETE`
    por tabela, na ordem inversa das chaves estrangeiras, numa transação só. Com as tabelas pequenas
    dos testes isso custa ~12 ms, contra ~150 ms de um `TRUNCATE` das 29 tabelas e ~480 ms do
    `drop_all` + `create_all` de antes. O schema não tem sequências hoje; se ganhar alguma, ela é
    reiniciada aqui também.

    Se as tabelas do banco não batem com as do modelo (por exemplo depois de
    `test_migration_db_catalog`, que derruba o schema `public` e roda o Alembic), o schema é
    recriado do zero (`DROP SCHEMA public CASCADE`, que leva junto tabelas fora do modelo, como a
    `alembic_version`)."""
    _reset_database()
    yield


@pytest.fixture()
def reset_database(database_url):
    """A mesma limpeza de `clean_db`, para o teste chamar no meio (ex.: test_clean_db.py)."""
    return _reset_database


@pytest.fixture()
def live_pg(database_url):
    """Credenciais do Postgres da sessão como alvo de conexão real (host/porta/db/user/senha)."""
    from sqlalchemy.engine import make_url

    url = make_url(database_url)
    return {
        "host": url.host,
        "port": url.port,
        "database": url.database,
        "username": url.username,
        "password": url.password,
    }


@pytest.fixture(autouse=True)
def _isolated_gitdirs(tmp_path_factory, monkeypatch):
    """Repositórios git dos sistemas vivem fora do workspace (change
    `isolate-workspace-repository`); o padrão `/gitdirs` não existe fora do container do portal.
    Cada teste ganha um diretório próprio, separado do de workspaces — testes que definem o seu
    (integração) sobrescrevem este valor depois."""
    monkeypatch.setenv("APPAIFORGE_GITDIRS_DIR", str(tmp_path_factory.mktemp("gitdirs")))


@pytest.fixture(autouse=True)
def _no_lru_settings(database_url):
    from appaiforge.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _join_reprovision_threads(monkeypatch, _isolated_gitdirs, _no_lru_settings):
    """Espera as threads de `systems._reprovision_async` que o teste disparou.

    Elas são daemon e ninguém as espera. Uma que atravessa para o teste seguinte chama
    `get_settings()` com o ambiente ainda sem os caminhos dele; se o `cache_clear()` do teste cai
    no meio dessa chamada, o `lru_cache` guarda o resultado velho depois da limpeza e o teste passa
    a ver `/workspaces` e `/configs` (falha intermitente no CI, `PermissionError`). Depender das
    três fixtures acima faz esta desmontar antes delas: a thread termina com o ambiente e os
    monkeypatches do teste que a criou.
    """
    import threading

    yield
    for thread in threading.enumerate():
        if thread.name.startswith("refresh-provider-"):
            thread.join(timeout=30)
            assert not thread.is_alive(), f"{thread.name} não terminou em 30 s"


def add_active_connection(
    system, alias: str, *, host: str = "db.interno", port: int = 5432, database: str = "app",
    username: str = "app", password: str = "senha", kind: str = "postgres", mode: str = "read_write",
    description: str | None = None, name: str | None = None,
) -> str:
    """Grava uma conexão no catálogo já autorizada e ativa no sistema (change add-db-manager-role),
    sem teste de rede nem reprovisionamento. Devolve o id da conexão."""
    from appaiforge.db import session_scope
    from appaiforge.models import DbConnection, DbConnectionGrant
    from appaiforge.security import encrypt_secret
    from appaiforge.services.connections import env_key

    with session_scope() as s:
        conn = DbConnection(
            name=name or f"{alias} ({system.slug})", kind=kind, host=host, port=port, database=database,
            username=username, password_encrypted=encrypt_secret(password), description=description,
        )
        s.add(conn)
        s.flush()
        s.add(DbConnectionGrant(
            connection_id=conn.id, system_id=system.id, max_mode=mode, mode=mode, active=True,
            alias=alias, alias_key=env_key(alias),
        ))
        return conn.id


@pytest.fixture()
def active_connection():
    """Fábrica de conexões ativas (ver `add_active_connection`)."""
    return add_active_connection


def admin_user():
    """Um admin para as ações que só ele pode fazer; criado na primeira vez que o teste precisa."""
    from sqlalchemy import select

    from appaiforge import auth
    from appaiforge.db import session_scope
    from appaiforge.models import User, UserType

    email = "admin-de-teste@t.local"
    with session_scope() as s:
        user = s.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is not None:
            s.expunge(user)
            return user
    return auth.create_user(email, "pw", UserType.admin.value)


@pytest.fixture()
def admin(database_url):
    return admin_user()


def register_active(system, alias: str, host: str, port: int, database: str, username: str, password: str,
                    kind: str = "postgres", description: str | None = None, mode: str = "read_write") -> dict:
    """Caminho real do catálogo (change add-db-manager-role): testa e cadastra a conexão, autoriza
    para o sistema com o alias e o modo e a liga — o que dispara o reprovisionamento, como o antigo
    cadastro por sistema fazia. Devolve a conexão do catálogo."""
    from appaiforge.services import connections

    conn = connections.create_connection(
        f"{alias} ({system.slug})", host, port, database, username, password, kind=kind, description=description,
    )
    actor = admin_user()
    grant = connections.grant_connection(conn["id"], system.id, alias, mode, actor=actor, confirmed=True)
    connections.activate(system, grant["grant_id"], actor=actor)
    return conn


@pytest.fixture()
def register_connection():
    """Fábrica de conexões ativas pelo serviço real (ver `register_active`)."""
    return register_active
