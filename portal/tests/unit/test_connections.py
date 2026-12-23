"""Unitários do catálogo de conexões (change add-db-manager-role, grupo 3; spec db-connections).

O cadastro exige conexão real, então os testes apontam para o Postgres da sessão (fixture
live_pg). O reprovisionamento é trocado por um registro em memória (`refreshes`): estes testes
não sobem containers.
"""

import json
import logging
from unittest.mock import patch

import pytest
from sqlalchemy import text

from appaiforge import auth
from appaiforge.db import session_scope
from appaiforge.models import DbConnection, User, UserType
from appaiforge.services import audit, connections
from appaiforge.services.systems import create_system

SA_JSON = json.dumps({"type": "service_account", "client_email": "sa@proj.iam.gserviceaccount.com"})


@pytest.fixture()
def refreshes(monkeypatch):
    calls: list[list[str]] = []
    monkeypatch.setattr(connections, "_refresh_systems", lambda ids: calls.append(list(dict.fromkeys(ids))))
    return calls


@pytest.fixture()
def people(clean_db, refreshes):
    admin = auth.create_user("admin@cat.local", "pw", UserType.admin.value)
    editor = auth.create_user("ed@cat.local", "pw", UserType.editor.value)
    dba = auth.create_user("dba@cat.local", "pw", UserType.editor.value)
    dba2 = auth.create_user("dba2@cat.local", "pw", UserType.app_user.value)
    with session_scope() as s:
        s.get(User, dba.id).db_manager = True
        s.get(User, dba2.id).db_manager = True
    dba.db_manager = dba2.db_manager = True
    return {"admin": admin, "editor": editor, "dba": dba, "dba2": dba2}


SECRET = "sup3r-senha-do-banco"


@pytest.fixture()
def target(live_pg):
    """Um usuário próprio no Postgres da sessão, com senha que não se confunde com nenhum outro
    campo — a senha padrão do container (`test`) é também o nome do usuário e do banco."""
    import psycopg

    with psycopg.connect(
        host=live_pg["host"], port=live_pg["port"], dbname=live_pg["database"],
        user=live_pg["username"], password=live_pg["password"], autocommit=True,
    ) as cx:
        exists = cx.execute("SELECT 1 FROM pg_roles WHERE rolname = 'catalogo_app'").fetchone()
        if not exists:
            cx.execute(f"CREATE ROLE catalogo_app LOGIN PASSWORD '{SECRET}'")
    return {**live_pg, "username": "catalogo_app", "password": SECRET}


def _create(target, name="vendas", actor=None, **kw):
    return connections.create_connection(
        name, target["host"], target["port"], target["database"], target["username"], target["password"],
        actor=actor, **kw,
    )


def _stored_password(conn_id):
    with session_scope() as s:
        return s.execute(
            text("SELECT password_encrypted FROM db_connections WHERE id = :id"), {"id": conn_id}
        ).scalar_one()


# --- Catálogo de conexões gerido pelo DB Manager ---

def test_db_manager_cadastra_conexao_sem_autorizacao(people, target):
    conn = _create(target, actor=people["dba"])
    assert conn["name"] == "vendas" and conn["kind"] == "postgres"
    assert connections.connection_systems(conn["id"]) == []


def test_db_manager_cadastra_conexao_mysql(people, monkeypatch):
    monkeypatch.setattr(connections, "_test_mysql", lambda *a: None)
    conn = connections.create_connection("estoque", "mysql-host", 3306, "estoque", "app", "pw", kind="mysql",
                                         actor=people["dba"])
    assert conn["kind"] == "mysql"


def test_admin_cadastra_conexao(people, target):
    assert _create(target, actor=people["admin"])["name"] == "vendas"


def test_dono_de_sistema_nao_cadastra(people, target):
    with pytest.raises(PermissionError):
        _create(target, actor=people["editor"])


def test_nome_repetido_no_catalogo(people, target):
    _create(target, actor=people["dba"])
    with pytest.raises(connections.NameTaken):
        _create(target, actor=people["dba2"])


def test_catalogo_compartilhado_entre_db_managers(people, target):
    conn = _create(target, actor=people["dba"])
    connections.update_connection(
        conn["id"], "vendas-prod", target["host"], target["port"], target["database"], target["username"],
        actor=people["dba2"],
    )
    assert [c["name"] for c in connections.list_catalog()] == ["vendas-prod"]


# --- Teste de conexão antes de salvar ---

def test_conexao_invalida_recusada(people, target):
    with pytest.raises(connections.ConnectionFailed):
        connections.create_connection("ruim", target["host"], target["port"], target["database"],
                                      target["username"], "senha-errada", actor=people["dba"])


def test_edicao_com_credencial_invalida_mantem_a_anterior(people, target):
    conn = _create(target, actor=people["dba"])
    before = _stored_password(conn["id"])
    with pytest.raises(connections.ConnectionFailed):
        connections.update_connection(conn["id"], "vendas", target["host"], target["port"], target["database"],
                                      target["username"], password="senha-errada", actor=people["dba"])
    assert _stored_password(conn["id"]) == before


# --- Credenciais protegidas ---

def test_senha_cifrada_em_repouso(people, target):
    conn = _create(target, actor=people["dba"])
    raw = _stored_password(conn["id"])
    assert target["password"] not in raw
    assert connections.decrypt_secret(raw) == target["password"]


def test_catalogo_nao_expoe_senha(people, target):
    conn = _create(target, actor=people["dba"])
    for item in (connections.list_catalog()[0], connections.get_catalog_connection(conn["id"])):
        assert "password" not in item and "password_encrypted" not in item
        assert target["password"] not in str(item)


def test_logs_nao_contem_senha(people, target, caplog):
    with caplog.at_level(logging.DEBUG, logger="appaiforge.services.connections"):
        conn = _create(target, actor=people["dba"])
        connections.update_connection(conn["id"], "vendas", target["host"], target["port"], target["database"],
                                      target["username"], password=target["password"], actor=people["dba"])
        connections.delete_connection(conn["id"], actor=people["dba"])
    assert target["password"] not in "\n".join(rec.getMessage() for rec in caplog.records)


def test_edicao_senha_vazia_mantem_a_atual(people, target):
    conn = _create(target, actor=people["dba"])
    connections.update_connection(conn["id"], "vendas", target["host"], target["port"], target["database"],
                                  target["username"], password=None, actor=people["dba"])
    assert connections.decrypt_secret(_stored_password(conn["id"])) == target["password"]


def test_edicao_com_senha_troca_a_cifra(people, target):
    conn = _create(target, actor=people["dba"])
    before = _stored_password(conn["id"])
    connections.update_connection(conn["id"], "vendas", target["host"], target["port"], target["database"],
                                  target["username"], password=target["password"], actor=people["dba"])
    after = _stored_password(conn["id"])
    assert after != before
    assert connections.decrypt_secret(after) == target["password"]


# --- Edição de conexão do catálogo ---

def test_tipo_nao_e_editavel(people, target):
    conn = _create(target, actor=people["dba"])
    with pytest.raises(TypeError):
        connections.update_connection(conn["id"], "vendas", target["host"], target["port"], target["database"],
                                      target["username"], kind="mysql", actor=people["dba"])
    assert connections.get_catalog_connection(conn["id"])["kind"] == "postgres"


def test_troca_de_senha_alcanca_todos_os_sistemas_ativos(people, target, refreshes):
    a = create_system(people["editor"], "A", "cat-a")
    b = create_system(people["editor"], "B", "cat-b")
    c = create_system(people["editor"], "C", "cat-c")
    conn = _create(target, actor=people["dba"])
    for sys_ in (a, b, c):
        connections.grant_connection(conn["id"], sys_.id, "vendas", actor=people["dba"])
    for sys_ in (a, b):
        grant = connections.list_system_connections(sys_.id)[0]
        connections.activate(sys_, grant["grant_id"], actor=people["editor"])
    refreshes.clear()
    connections.update_connection(conn["id"], "vendas", target["host"], target["port"], target["database"],
                                  target["username"], password=target["password"], actor=people["dba"])
    assert refreshes == [sorted([a.id, b.id], key=[a.id, b.id].index)]


def test_edicao_lista_sistemas_afetados(people, target):
    a = create_system(people["editor"], "A", "cat-la")
    conn = _create(target, actor=people["dba"])
    connections.grant_connection(conn["id"], a.id, "vendas", actor=people["dba"])
    assert [x["slug"] for x in connections.connection_systems(conn["id"])] == ["cat-la"]


def test_renomear_no_catalogo_nao_reprovisiona(people, target, refreshes):
    a = create_system(people["editor"], "A", "cat-rn")
    conn = _create(target, actor=people["dba"])
    connections.grant_connection(conn["id"], a.id, "vendas", actor=people["dba"])
    grant = connections.list_system_connections(a.id)[0]
    connections.activate(a, grant["grant_id"], actor=people["editor"])
    refreshes.clear()
    connections.update_connection(conn["id"], "vendas-novo-nome", target["host"], target["port"],
                                  target["database"], target["username"], actor=people["dba"])
    assert refreshes == []
    assert connections.list_system_connections(a.id)[0]["alias"] == "vendas"


# --- Descrição da conexão no catálogo ---

def test_descricao_visivel_ao_dono(people, target):
    a = create_system(people["editor"], "A", "cat-desc")
    conn = _create(target, actor=people["dba"], description="Banco de produção")
    connections.grant_connection(conn["id"], a.id, "vendas", actor=people["dba"])
    assert connections.list_system_connections(a.id)[0]["description"] == "Banco de produção"


def test_cadastro_sem_descricao(people, target):
    assert _create(target, actor=people["dba"])["description"] is None


# --- Dados da conexão restritos a quem gere o catálogo (task 3.2) ---

_HIDDEN = ("host", "port", "database", "username")


@pytest.mark.parametrize(
    ("kind", "host", "port", "database", "username", "password"),
    [
        ("postgres", "pg.interno", 5432, "vendas", "app_pg", "pw"),
        ("mysql", "my.interno", 3306, "estoque", "app_my", "pw"),
        ("bigquery", "meu-projeto-gcp", 0, "meu_dataset", "", SA_JSON),
    ],
)
def test_projecao_do_dono_sem_endereco(people, kind, host, port, database, username, password):
    a = create_system(people["editor"], "A", f"cat-proj-{kind}")
    with patch.object(connections, "test_connection", lambda *a: None):
        conn = connections.create_connection(f"c-{kind}", host, port, database, username, password, kind=kind,
                                             actor=people["dba"])
    connections.grant_connection(conn["id"], a.id, "principal", actor=people["dba"])
    owner = connections.list_system_connections(a.id)[0]
    for field in _HIDDEN:
        assert field not in owner
    dump = json.dumps(owner)
    for secret in (host, database, "sa@proj.iam.gserviceaccount.com", "app_pg", "app_my"):
        assert secret not in dump
    assert owner["kind"] == kind and owner["name"] == f"c-{kind}"
    # quem gere o catálogo vê o endereço
    catalog = connections.get_catalog_connection(conn["id"])
    assert catalog["host"] == host and catalog["database"] == database


# --- Exclusão de conexão do catálogo ---

def test_exclusao_sem_uso(people, target):
    conn = _create(target, actor=people["dba"])
    assert connections.delete_connection(conn["id"], actor=people["dba"]) == {"systems": [], "rotate_key": False}
    assert connections.list_catalog() == []


def test_exclusao_em_uso_pede_confirmacao(people, target, refreshes):
    a = create_system(people["editor"], "A", "cat-del-a")
    b = create_system(people["editor"], "B", "cat-del-b")
    conn = _create(target, actor=people["dba"])
    for sys_ in (a, b):
        connections.grant_connection(conn["id"], sys_.id, "vendas", actor=people["dba"])
    with pytest.raises(connections.NeedsConfirmation) as exc:
        connections.delete_connection(conn["id"], actor=people["dba"])
    assert [s["slug"] for s in exc.value.systems] == ["cat-del-a", "cat-del-b"]
    assert len(connections.list_catalog()) == 1


def test_exclusao_revoga_acesso_e_avisa_o_dono(people, target, refreshes):
    a = create_system(people["editor"], "A", "cat-del-r")
    conn = _create(target, actor=people["dba"])
    connections.grant_connection(conn["id"], a.id, "vendas", actor=people["dba"])
    grant = connections.list_system_connections(a.id)[0]
    connections.activate(a, grant["grant_id"], actor=people["editor"])
    refreshes.clear()
    connections.delete_connection(conn["id"], actor=people["dba"], confirmed=True)
    assert connections.list_system_connections(a.id) == []
    assert connections.active_connections(a.id) == []
    assert refreshes == [[a.id]]
    [notice] = connections.list_notices(a.id)
    assert notice["kind"] == "connection_deleted" and notice["alias"] == "vendas"


# --- Saúde ---

def test_check_connection_health_saudavel(people, target):
    conn = _create(target, actor=people["dba"])
    connections.check_connection_health(conn["id"])
    item = connections.get_catalog_connection(conn["id"])
    assert item["status"] == "healthy" and item["status_checked_at"] is not None


def test_check_connection_health_degradado(people, target):
    conn = _create(target, actor=people["dba"])
    with patch("appaiforge.services.connections.psycopg.connect", side_effect=Exception("timeout")):
        connections.check_connection_health(conn["id"])
    assert connections.get_catalog_connection(conn["id"])["status"] == "degraded"


def test_check_connection_health_nao_levanta_excecao(people, target):
    conn = _create(target, actor=people["dba"])
    with patch("appaiforge.services.connections.psycopg.connect", side_effect=RuntimeError("falha inesperada")):
        connections.check_connection_health(conn["id"])


def test_check_connection_health_credencial_que_nao_decifra_fica_degradada(people, target, caplog):
    """Credencial gravada com outra chave (ou corrompida): a conexão não tem como ser usada, então
    fica degradada como qualquer outra que não conecta, e o log diz por quê sem traceback."""
    conn = _create(target, actor=people["dba"])
    with session_scope() as s:
        s.get(DbConnection, conn["id"]).password_encrypted = "x"
    with patch("appaiforge.services.connections.psycopg.connect") as connect, caplog.at_level("WARNING"):
        connections.check_connection_health(conn["id"])
    connect.assert_not_called()
    item = connections.get_catalog_connection(conn["id"])
    assert item["status"] == "degraded" and item["status_checked_at"] is not None
    [record] = [r for r in caplog.records if conn["id"] in r.getMessage()]
    assert "não decifra" in record.getMessage() and record.exc_info is None


def test_nunca_verificada_fica_desconhecida(people, target):
    assert _create(target, actor=people["dba"])["status"] == "unknown"
    assert connections.list_degraded_connections() == []


def test_degradadas_listam_os_sistemas_autorizados(people, target):
    a = create_system(people["editor"], "A", "cat-deg")
    conn = _create(target, actor=people["dba"])
    connections.grant_connection(conn["id"], a.id, "vendas", actor=people["dba"])
    with patch("appaiforge.services.connections.psycopg.connect", side_effect=Exception("timeout")):
        connections.check_connection_health(conn["id"])
    [degraded] = connections.list_degraded_connections()
    assert degraded["id"] == conn["id"]
    assert [s["slug"] for s in degraded["systems"]] == ["cat-deg"]


def test_saude_uma_vez_por_conexao_inclusive_sem_autorizacao(people, target):
    a = create_system(people["editor"], "A", "cat-h1")
    b = create_system(people["editor"], "B", "cat-h2")
    shared = _create(target, "compartilhada", actor=people["dba"])
    loose = _create(target, "sem-autorizacao", actor=people["dba"])
    for sys_ in (a, b):
        connections.grant_connection(shared["id"], sys_.id, "vendas", actor=people["dba"])
    checked: list[str] = []
    with patch.object(connections, "check_connection_health", side_effect=checked.append):
        connections.check_all_connections_health()
    assert sorted(checked) == sorted([shared["id"], loose["id"]])


# --- Auditoria (task 3.4) ---

def test_auditoria_do_catalogo_sem_endereco_nem_segredo(people, target):
    conn = _create(target, actor=people["dba"])
    connections.update_connection(conn["id"], "vendas", target["host"], target["port"], target["database"],
                                  target["username"], password=target["password"], actor=people["dba"])
    connections.delete_connection(conn["id"], actor=people["dba"])
    entries = {e["action"]: e for e in audit.list_global(resource_type="connection")}
    assert {"conn.create", "conn.update", "conn.delete"} <= set(entries)
    for entry in entries.values():
        dump = json.dumps(entry["details"])
        assert target["password"] not in dump
        assert target["host"] not in dump
        assert entry["actor_email"] == "dba@cat.local"
        assert entry["system_id"] is None


@pytest.mark.parametrize(
    ("kind", "expected_start"),
    [
        ("postgres", "postgresql://u:pw@h:5432/d"),
        ("mysql", "mysql://u:pw@h:5432/d"),
        ("bigquery", "bigquery://h/d?credentials_base64="),
    ],
)
def test_connection_string_scheme_por_tipo(kind, expected_start):
    from appaiforge.models import DbConnection

    conn = DbConnection(kind=kind, host="h", port=5432, database="d", username="u")
    assert connections.connection_string(conn, "pw").startswith(expected_start)


# --- DSN com cada parte codificada e host validado (pentest A-31) ---

def test_senha_nao_troca_o_destino_do_dsn():
    from urllib.parse import unquote, urlparse

    from appaiforge.models import DbConnection

    conn = DbConnection(kind="postgres", host="banco.interno", port=5432, database="vendas", username="app")
    senha = "x@169.254.169.254:80/outro?sslmode=disable#"
    parsed = urlparse(connections.connection_string(conn, senha))
    assert (parsed.hostname, parsed.port, parsed.path) == ("banco.interno", 5432, "/vendas")
    assert unquote(parsed.password) == senha and parsed.query == "" and parsed.fragment == ""


def test_usuario_e_banco_tambem_vao_codificados():
    from urllib.parse import unquote, urlparse

    from appaiforge.models import DbConnection

    conn = DbConnection(kind="mysql", host="h", port=3306, database="a/b?c", username="u@x:y")
    parsed = urlparse(connections.connection_string(conn, "p:w"))
    assert parsed.hostname == "h" and unquote(parsed.username) == "u@x:y"
    assert parsed.password == "p:w"  # `:` na senha segue cru: os proxies antigos leem igual
    assert unquote(parsed.path) == "/a/b?c" and parsed.query == ""


def test_senha_comum_nao_muda_de_forma():
    from appaiforge.models import DbConnection

    conn = DbConnection(kind="postgres", host="h", port=5432, database="d", username="u")
    assert connections.connection_string(conn, "Abc!123$x-_.~") == "postgresql://u:Abc!123$x-_.~@h:5432/d"


@pytest.mark.parametrize("host", ["a@b", "h/x", "h:5433", "h?x=1", "h#f", "", " ", "h h", "-h"])
def test_host_com_delimitador_de_url_e_recusado(host):
    with pytest.raises(connections.ConnectionFailed, match="host"):
        connections.test_connection("postgres", host, 5432, "d", "u", "p")


# --- TLS por conexão (pentest A-16) ---

def _ca_pem() -> str:
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ca-de-teste")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now)
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode()


def test_dsn_sem_tls_fica_como_sempre_foi():
    conn = DbConnection(kind="postgres", host="pg.interno", port=5432, database="app", username="u")
    assert connections.connection_string(conn, "pw") == "postgresql://u:pw@pg.interno:5432/app"
    conn.tls_mode = "disable"
    assert "?" not in connections.connection_string(conn, "pw")


def test_dsn_leva_o_modo_e_a_ca():
    import base64
    from urllib.parse import parse_qs, urlparse

    ca = _ca_pem()
    conn = DbConnection(kind="mysql", host="my.interno", port=3306, database="app", username="u",
                        tls_mode="verify-full", tls_ca=ca)
    parsed = urlparse(connections.connection_string(conn, "p@ss"))
    query = parse_qs(parsed.query)
    assert parsed.hostname == "my.interno" and query["sslmode"] == ["verify-full"]
    raw = query["sslrootcert_b64"][0]
    assert base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode() == ca
    conn.tls_mode = "require"  # a CA só vale quando o certificado é conferido
    assert connections.connection_string(conn, "p@ss").endswith("/app?sslmode=require")


def test_modo_e_ca_sao_validados():
    ca = _ca_pem()
    assert connections._clean_tls("postgres", None, None) == ("disable", None)
    assert connections._clean_tls("postgres", "require", ca) == ("require", None)
    assert connections._clean_tls("mysql", "verify-full", f"  {ca}  ")[1].strip() == ca.strip()
    assert connections._clean_tls("bigquery", "verify-full", ca) == ("disable", None)
    with pytest.raises(ValueError, match="modo de TLS"):
        connections._clean_tls("postgres", "prefer", None)
    for lixo in ("isto não é um certificado", "-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----"):
        with pytest.raises(ValueError, match="PEM"):
            connections._clean_tls("postgres", "verify-full", lixo)


def test_exigir_tls_num_banco_sem_tls_falha_no_cadastro(people, target):
    """O Postgres dos testes não tem TLS: exigir não pode recuar para texto puro."""
    with pytest.raises(connections.ConnectionFailed):
        connections.create_connection("com-tls", **target, tls_mode="require", actor=people["dba"])
    view = connections.create_connection("sem-tls", **target, tls_mode="disable", actor=people["dba"])
    assert view["tls_mode"] == "disable" and view["tls_ca"] == ""


def test_mudar_o_tls_testa_de_novo_e_reinicia_os_sistemas(people, target, refreshes):
    a = create_system(people["editor"], "A", "cat-tls")
    view = connections.create_connection("banco", **target, actor=people["dba"])
    connections.grant_connection(view["id"], a.id, "principal", actor=people["dba"])
    grant = connections.list_system_connections(a.id)[0]
    connections.activate(a, grant["grant_id"], actor=people["editor"])
    refreshes.clear()
    edit = {k: target[k] for k in ("host", "port", "database", "username")}
    with pytest.raises(connections.ConnectionFailed):  # o banco não tem TLS: a troca é recusada
        connections.update_connection(view["id"], "banco", **edit, tls_mode="require", actor=people["dba"])
    assert connections.get_catalog_connection(view["id"])["tls_mode"] == "disable" and not refreshes

    testes = []
    with patch.object(connections, "test_connection", lambda *a: testes.append(a[6:])):
        connections.update_connection(view["id"], "banco", **edit, tls_mode="require", actor=people["dba"])
        assert testes == [("require", None)] and refreshes == [[a.id]]
        # sem `tls_mode`, a edição mantém o TLS e não testa nem reinicia nada
        connections.update_connection(view["id"], "banco", **edit, actor=people["dba"])
    assert testes == [("require", None)] and len(refreshes) == 1
    assert connections.get_catalog_connection(view["id"])["tls_mode"] == "require"
    with session_scope() as s:
        conn = s.get(DbConnection, view["id"])
        assert connections.connection_string(conn, "x").endswith("?sslmode=require")


def test_dono_do_sistema_nao_ve_o_tls(people, target):
    a = create_system(people["editor"], "A", "cat-tls-dono")
    view = connections.create_connection("banco", **target, actor=people["dba"])
    connections.grant_connection(view["id"], a.id, "principal", actor=people["dba"])
    owner = connections.list_system_connections(a.id)[0]
    assert "tls_mode" not in owner and "tls_ca" not in owner


def test_mysql_sem_tls_conclui_a_autenticacao_completa_do_mysql_8():
    """`caching_sha2_password` sem TLS: a senha vai cifrada com a chave RSA do servidor. O driver
    termina essa troca sem devolver o pacote final; pelo plugin do portal, isso encerra a
    autenticação em vez de quebrar o teste de conexão."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    assert "auth_plugin_map" not in connections._mysql_tls_kwargs("require", None)
    kwargs = connections._mysql_tls_kwargs("disable", None)
    assert kwargs["ssl_disabled"] is True
    handler_class = kwargs["auth_plugin_map"]["caching_sha2_password"]

    class Packet:
        def __init__(self, data: bytes) -> None:
            self._data, self._pos = data, 0

        def is_auth_switch_request(self) -> bool:
            return self._data[:1] == b"\xfe"

        def is_extra_auth_data(self) -> bool:
            return self._data[:1] == b"\x01"

        def advance(self, n: int) -> None:
            self._pos += n

        def read_uint8(self) -> int:
            self._pos += 1
            return self._data[self._pos - 1]

        def check_error(self) -> None:
            pass

    class Conn:
        password, salt, _secure = b"segredo", b"s" * 20, False
        server_public_key = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        sent: list[bytes] = []

        def write_packet(self, data: bytes) -> None:
            self.sent.append(data)

        def _read_packet(self) -> Packet:
            return Packet(b"\x00")  # OK do servidor

    conn = Conn()
    result = handler_class(conn).authenticate(Packet(b"\x01\x04"))  # 4 = o servidor pede a troca completa
    assert len(conn.sent) == 1 and len(conn.sent[0]) == 256  # a senha saiu cifrada, não em texto puro
    assert result is None or result.is_auth_switch_request() is False
