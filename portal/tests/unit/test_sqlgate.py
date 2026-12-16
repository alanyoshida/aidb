"""Unitários do classificador canônico (spec destructive-gate, task 1.1)."""

import pytest

from appaiforge.app_template import sqlgate
from appaiforge.app_template.sqlgate import Blocked, Confirmable, Normal


def _cls(sql: str):
    return type(sqlgate.classify(sql))


def test_delete_por_pk_e_normal():
    assert _cls("DELETE FROM clientes WHERE id = 3") is Normal
    assert isinstance(sqlgate.classify("DELETE FROM clientes WHERE id = 3"), Normal)


def test_delete_sem_where_e_confirmavel():
    result = sqlgate.classify("DELETE FROM clientes")
    assert isinstance(result, Confirmable)
    assert "WHERE" in result.reason


def test_delete_por_cidade_e_confirmavel():
    assert isinstance(sqlgate.classify("DELETE FROM clientes WHERE cidade = 'São Paulo'"), Confirmable)


def test_update_sem_where_e_confirmavel():
    assert _cls("UPDATE clientes SET ativo = false") is Confirmable


def test_update_por_pk_e_normal():
    assert _cls("UPDATE clientes SET ativo = false WHERE id = 3") is Normal


@pytest.mark.parametrize("sql", [
    "UPDATE clientes SET ativo = false WHERE 1 = 1",
    "UPDATE clientes SET ativo = false WHERE id = 1 OR 1 = 1",
    "DELETE FROM clientes WHERE TRUE",
    "DELETE FROM clientes WHERE id IN (1, 2, 3)",
    "DELETE FROM clientes WHERE criado_em < now()",
    "DELETE FROM clientes WHERE id = (SELECT id FROM clientes LIMIT 1)",
])
def test_where_nao_escopado_degrada_para_confirmavel(sql):
    assert _cls(sql) is Confirmable


def test_conjuncao_de_igualdades_e_normal():
    assert _cls("DELETE FROM clientes WHERE id = 3 AND tenant_id = 7") is Normal


@pytest.mark.parametrize("sql", [
    "DROP TABLE clientes",
    "truncate table clientes",
    "ALTER TABLE clientes DROP COLUMN email",
    "CREATE TABLE x (id int)",
    "GRANT ALL ON clientes TO public",
])
def test_ddl_e_bloqueado(sql):
    assert _cls(sql) is Blocked


def test_drop_escondido_em_cte_e_comentario_e_bloqueado():
    result = sqlgate.classify("WITH x AS (SELECT 1) /* limpeza */ DROP TABLE clientes")
    assert isinstance(result, Blocked)
    assert "DROP" in result.reason


def test_multiplas_statements_assumem_pior_classe():
    assert _cls("SELECT 1; DROP TABLE clientes") is Blocked
    assert _cls("DELETE FROM clientes; DELETE FROM other WHERE id = 1") is Confirmable
    assert _cls("SELECT 1; DELETE FROM t WHERE id = 1") is Normal


def test_select_e_insert_sao_normais():
    assert _cls("SELECT * FROM clientes") is Normal
    assert _cls("INSERT INTO clientes (nome) VALUES ('Ana')") is Normal


def test_parser_nao_interpreta_e_bloqueado():
    result = sqlgate.classify(";;; selet * fro clientes ~~")
    assert isinstance(result, Blocked)


def test_estimate_rows_sql_para_confirmavel():
    result = sqlgate.classify("DELETE FROM clientes WHERE cidade = 'São Paulo'")
    assert isinstance(result, Confirmable)
    sql = sqlgate.estimate_rows_sql(
        __import__("sqlglot").parse_one("DELETE FROM clientes WHERE cidade = 'São Paulo'", dialect="postgres")
    )
    assert sql.upper().startswith("SELECT COUNT(*)")
    assert "clientes" in sql.lower()
    assert "cidade" in sql.lower()


def test_copia_do_gated_mcp_identica_ao_classificador_canonico():
    from pathlib import Path

    canonico = Path(sqlgate.__file__)
    copia_mcp = Path(__file__).resolve().parents[3] / "base-image" / "gated-mcp" / "sqlgate.py"
    assert copia_mcp.read_bytes() == canonico.read_bytes(), (
        "base-image/gated-mcp/sqlgate.py divergiu de app_template/sqlgate.py; "
        "copie o original para o gated-mcp"
    )


def test_copia_do_dbproxy_identica_ao_classificador_canonico():
    from pathlib import Path

    canonico = Path(sqlgate.__file__)
    copia_dbproxy = Path(__file__).resolve().parents[3] / "base-image" / "dbproxy" / "sqlgate.py"
    assert copia_dbproxy.read_bytes() == canonico.read_bytes(), (
        "base-image/dbproxy/sqlgate.py divergiu de app_template/sqlgate.py; "
        "copie o original para o dbproxy"
    )


def test_statement_que_so_falha_no_tokenizer_e_bloqueada_sem_levantar():
    """Regressão: `select $$` (probe interno do cliente `mysql` oficial,
    mandado antes de qualquer statement do usuário) quebra o tokenizer do
    sqlglot com TokenError (não ParseError) sob o dialeto postgres —
    descoberto pelo proxy MySQL (task 3.1) contra um cliente `mysql` real.
    O classificador promete nunca levantar exceção; sem capturar
    `SqlglotError` (base de ParseError e TokenError), essa promessa quebra."""
    result = sqlgate.classify("select $$")
    assert isinstance(result, Blocked)


def test_reset_query_do_asyncpg_e_normal():
    """Achado real (change agent-https-forward-proxy, testado ao vivo):
    `UNLISTEN *` sozinho derruba o tokenizer do sqlglot inteiro (não
    reconhece `UNLISTEN`, tenta ler o `*` como multiplicação) — e é
    exatamente o reset que o próprio asyncpg manda ao devolver uma conexão
    pro pool (`Connection.get_reset_query()`). Sem tratamento, toda app
    gerada usando `asyncpg.create_pool()` (padrão comum) ficava bloqueada
    pelo gate a cada devolução de conexão — nenhum dos comandos do reset
    toca dado de tabela."""
    result = sqlgate.classify(
        "SELECT pg_advisory_unlock_all(); CLOSE ALL; UNLISTEN *; RESET ALL;"
    )
    assert isinstance(result, Normal)


def test_unlisten_star_escondendo_delete_nao_vira_normal():
    """O fallback por pedaço (`;`) não deve deixar passar algo perigoso só
    porque está ao lado de um `UNLISTEN *` válido — cada pedaço continua
    classificado por conta própria."""
    result = sqlgate.classify("UNLISTEN *; DELETE FROM clientes;")
    assert isinstance(result, Confirmable)


# --- DDL aditiva (change agent-db-access-via-mcp-only, D5) ---------------------------------

@pytest.mark.parametrize("sql", [
    "CREATE TABLE entregas (id serial primary key, pedido_id int)",
    "CREATE TABLE IF NOT EXISTS resumo AS SELECT 1 AS x",
    "CREATE SCHEMA logistica",
    "CREATE SCHEMA IF NOT EXISTS logistica",
    "CREATE INDEX ix_pedidos_cliente ON pedidos (cliente)",
    "CREATE UNIQUE INDEX ux_pedidos ON pedidos (codigo)",
    "CREATE VIEW v_pedidos AS SELECT * FROM pedidos",
    "CREATE SEQUENCE seq_pedidos",
    "ALTER TABLE pedidos ADD COLUMN prazo date",
    "ALTER TABLE pedidos ADD COLUMN a int, ADD COLUMN b int",
    "CREATE TABLE a (id int); INSERT INTO a (id) VALUES (1)",
])
def test_ddl_aditiva(sql):
    assert sqlgate.is_additive_ddl(sql) is True


@pytest.mark.parametrize("sql", [
    "ALTER TABLE pedidos DROP COLUMN prazo",
    "ALTER TABLE pedidos ALTER COLUMN valor TYPE text",
    "ALTER TABLE pedidos RENAME COLUMN a TO b",
    "ALTER TABLE pedidos ADD COLUMN a int, DROP COLUMN b",
    "CREATE OR REPLACE VIEW v AS SELECT 1",
    "CREATE TABLE a (id int); DROP TABLE b",
    "CREATE FUNCTION f() RETURNS int AS 'select 1' LANGUAGE sql",
    "CREATE TRIGGER t AFTER INSERT ON a FOR EACH ROW EXECUTE FUNCTION f()",
    "CREATE EXTENSION pgcrypto",
    "CREATE ROLE leitor",
    "CREATE DATABASE outro",
    "DROP TABLE pedidos",
    "TRUNCATE pedidos",
    "DELETE FROM pedidos",
    "INSERT INTO pedidos (id) VALUES (1)",
    "SELECT 1",
    "",
    "isto não é sql",
])
def test_nao_e_ddl_aditiva(sql):
    assert sqlgate.is_additive_ddl(sql) is False


def test_ddl_aditiva_continua_bloqueada_no_classify():
    """A app gerada usa `classify`: DDL aditiva segue bloqueada para ela."""
    assert _cls("CREATE TABLE entregas (id int)") is Blocked


@pytest.mark.parametrize("sql,esperado", [
    ("CREATE TABLE a (id INT AUTO_INCREMENT PRIMARY KEY, n VARCHAR(20)) ENGINE=InnoDB", True),
    ("ALTER TABLE p ADD COLUMN x INT AFTER y", True),
    # sintaxe MySQL que o parser não entende: nunca vira DDL aditiva (lado seguro)
    ("CREATE TABLE `a` (`id` int)", False),
    ("ALTER TABLE p MODIFY COLUMN x BIGINT", False),
])
def test_ddl_aditiva_em_sintaxe_mysql(sql, esperado):
    assert sqlgate.is_additive_ddl(sql) is esperado


# --- escrita (read_only no listener do agente, change agent-db-access-via-mcp-only, D6) ----

@pytest.mark.parametrize("sql", [
    "INSERT INTO pedidos (id) VALUES (1)",
    "UPDATE pedidos SET valor = 1 WHERE id = 1",
    "DELETE FROM pedidos WHERE id = 1",
    "DELETE FROM pedidos",
    "CREATE TABLE a (id int)",
    "DROP TABLE a",
    "COPY pedidos FROM STDIN",
    "SELECT * INTO copia FROM pedidos",
    "SELECT 1; INSERT INTO a (id) VALUES (1)",
    "ALTER TABLE p MODIFY COLUMN x BIGINT",
    "EXPLAIN ANALYZE INSERT INTO a (id) VALUES (1)",
    "CALL processa()",
    "isto não é sql",
])
def test_is_write_reconhece_escrita(sql):
    assert sqlgate.is_write(sql) is True


@pytest.mark.parametrize("sql", [
    "SELECT * FROM pedidos",
    "SELECT 1 UNION SELECT 2",
    "EXPLAIN SELECT 1",
    "SET NAMES utf8mb4",
    "SHOW TABLES",
    "BEGIN",
    "COMMIT",
    "ROLLBACK",
    "SELECT pg_advisory_unlock_all(); CLOSE ALL; UNLISTEN *; RESET ALL;",
])
def test_is_write_libera_leitura_e_sessao(sql):
    assert sqlgate.is_write(sql) is False


# --- comandos que o parser não modela (exp.Command) não passam como normais --------------------
# Achado da change agent-db-access-via-mcp-only: o sqlglot cai em `Command` para sintaxe que não
# entende (DDL de MySQL, crases, CALL, PREPARE...) e o gate tratava isso como DML normal.

@pytest.mark.parametrize("sql", [
    "ALTER TABLE p MODIFY COLUMN x BIGINT",
    "ALTER TABLE p CHANGE x y INT",
    "ALTER TABLE `p` ADD COLUMN x INT",
    "CREATE TABLE `p` (id INT)",
    "TRUNCATE `p`",
    "RENAME TABLE p TO q",
    "CREATE USER u",
    "ALTER USER u IDENTIFIED BY 'x'",
])
def test_ddl_que_o_parser_nao_modela_e_bloqueada_como_ddl(sql):
    result = sqlgate.classify(sql)
    assert isinstance(result, Blocked), sql
    assert "DDL" in result.reason


@pytest.mark.parametrize("sql", [
    "CALL limpa_tudo()",
    "DO $$ BEGIN DELETE FROM p; END $$",
    "PREPARE s AS DELETE FROM p",
    "EXECUTE s",
    "OPTIMIZE TABLE p",
    "LOCK TABLES p WRITE",
    "VACUUM",
    "REINDEX TABLE p",
    "REFRESH MATERIALIZED VIEW v",
])
def test_comando_nao_interpretado_e_bloqueado(sql):
    assert isinstance(sqlgate.classify(sql), Blocked), sql


@pytest.mark.parametrize("sql, esperado", [
    ("EXPLAIN ANALYZE DELETE FROM p", Confirmable),
    ("EXPLAIN (ANALYZE, BUFFERS) DELETE FROM p", Confirmable),
    ("EXPLAIN ANALYZE VERBOSE DELETE FROM p WHERE id = 1", Normal),
    ("EXPLAIN ANALYZE SELECT 1", Normal),
    ("EXPLAIN ANALYZE DROP TABLE p", Blocked),
])
def test_explain_analyze_e_classificado_pela_statement_que_executa(sql, esperado):
    assert _cls(sql) is esperado, sql


@pytest.mark.parametrize("sql", [
    "SET NAMES utf8mb4",
    "SHOW TABLES",
    "SHOW VARIABLES LIKE 'sql_mode'",
    "show standard_conforming_strings",
    "SHOW WARNINGS",
    "RESET ALL",
    "EXPLAIN SELECT * FROM p",
    "SELECT pg_advisory_unlock_all(); CLOSE ALL; UNLISTEN *; RESET ALL;",
])
def test_comandos_de_sessao_e_inspecao_continuam_normais(sql):
    assert _cls(sql) is Normal, sql


def test_ddl_mysql_nao_modelada_nao_conta_como_aditiva():
    assert not sqlgate.is_additive_ddl("ALTER TABLE p MODIFY COLUMN x BIGINT")
    assert not sqlgate.is_additive_ddl("CREATE TABLE `p` (id INT)")
