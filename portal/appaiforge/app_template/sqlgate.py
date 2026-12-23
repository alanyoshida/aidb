"""Classificador canônico de statements SQL do gate (ADR 0017; spec destructive-gate).

Única fonte de verdade da classificação — usada pelo portal (gate do agente) e
pela app gerada (camada dbgate). Três classes:

- Normal:      DML escopado a linhas (ex.: DELETE por chave de igualdade) — sem atrito.
- Confirmable: DELETE/UPDATE sem WHERE restritivo (tabela inteira ou conjunto amplo).
- Blocked:     DDL (DROP/TRUNCATE/ALTER/CREATE/GRANT/REVOKE/...) e statements que o
               parser não consegue interpretar (postura segura).

Regras de restrição de WHERE: apenas conjunções (AND) de igualdades
`coluna = valor/parâmetro` contendo pelo menos uma coluna contam como escopo de
linha; OR, IN, desigualdades, subqueries e tautologias (1=1, TRUE) degradam para
confirmável. Múltiplas statements numa mesma string assumem a pior classe.

A classificação percorre a árvore inteira, não só a statement de topo: uma escrita dentro de
CTE ou subquery (`WITH d AS (DELETE …) SELECT 1`) vale pela classe dela, e a statement deixa
de contar como leitura. Comentário executável do MySQL (`/*! … */`) é sempre bloqueado — o
parser o lê como comentário e o banco o executa, então o gate avaliaria um texto e o banco
outro. `COPY` de/para arquivo ou programa, `SELECT … INTO`, `SET` que sai do escopo da sessão
e funções que alcançam o servidor do banco (arquivo, backend, `dblink`) também são bloqueados.
"""

import dataclasses
import re

import sqlglot
from sqlglot import exp

DDL_KEYS = {
    "drop",
    "truncate",
    "truncatetable",
    "alter",
    "create",
    "grant",
    "revoke",
    "comment",
    "rename",
    "attach",
    "detach",
}

# `UNLISTEN *` é o único padrão conhecido que derruba o tokenizer do
# sqlglot inteiro (ele não reconhece `UNLISTEN` e tenta ler o `*` como
# multiplicação) — é exatamente o que o asyncpg manda sozinho ao devolver
# uma conexão pro pool (`Connection.get_reset_query()`:
# `SELECT pg_advisory_unlock_all(); CLOSE ALL; UNLISTEN *; RESET ALL;`).
# Casamento estrito por padrão (não por palavra-chave solta) — qualquer
# outra coisa que o parser não entenda continua bloqueada, postura padrão.
_UNLISTEN_STAR_RE = re.compile(r"^unlisten\s+\*$", re.IGNORECASE)


@dataclasses.dataclass
class Normal:
    """DML escopado a linhas — executa sem atrito."""


@dataclasses.dataclass
class Confirmable:
    """Afeta conjunto amplo — exige confirmação explícita."""

    reason: str


@dataclasses.dataclass
class Blocked:
    """Sempre recusada pelo gate."""

    reason: str


_RANK = {Normal: 0, Confirmable: 1, Blocked: 2}


def _worst(results) -> object:
    worst: tuple[int, object] = (0, Normal())
    for result in results:
        rank = _RANK[type(result)]
        if rank > worst[0]:
            worst = (rank, result)
    return worst[1]


# Comentário executável: o MySQL executa o conteúdo de `/*! … */` (e o MariaDB, o de
# `/*M! … */`), mas todo parser o descarta como comentário. A checagem é no texto bruto, sem
# tentar reconhecer literais de string: as regras de escape diferem entre os bancos, e errar o
# limite de uma string reabriria o desvio. O custo é recusar um literal que contenha a sequência.
_EXECUTABLE_COMMENT_RE = re.compile(r"/\*M?!", re.IGNORECASE)
_EXECUTABLE_COMMENT_REASON = "comentário executável (/*! … */) não é aceito pelo gate"


def has_executable_comment(sql: str) -> bool:
    return bool(_EXECUTABLE_COMMENT_RE.search(sql))


DIALECTS = ("postgres", "bigquery")

# `LOAD DATA` e `EXPORT DATA` (BigQuery) movem dados em massa de/para armazenamento externo.
_BULK_TRANSFER_TYPES = tuple(t for t in (getattr(exp, "LoadData", None), getattr(exp, "Export", None)) if t)


def _dialect(dialect: str) -> str:
    """Dialeto desconhecido cai no padrão, que recusa o que não entende."""
    return dialect if dialect in DIALECTS else "postgres"


def classify(sql: str, dialect: str = "postgres"):
    """Classifica o texto (uma ou mais statements) — nunca levanta exceção.

    `dialect` escolhe como o texto é lido: `postgres` (padrão, vale também para MySQL) ou
    `bigquery`, que aceita nome entre crases e a sintaxe própria dele."""
    if has_executable_comment(sql):
        return Blocked(_EXECUTABLE_COMMENT_REASON)
    try:
        statements = [s for s in sqlglot.parse(sql, dialect=_dialect(dialect)) if s is not None]
    except sqlglot.errors.SqlglotError as exc:
        return _classify_unparseable_batch(sql, exc, dialect)

    if not statements:
        return Blocked("statement vazia")

    return _worst(_classify_one(s) for s in statements)


def _classify_unparseable_batch(sql: str, original_exc: Exception, dialect: str = "postgres") -> object:
    """O sqlglot falhou pra string inteira — tenta nos pedaços separados
    por `;` antes de desistir, porque um único trecho que ele não entende
    (ex.: `UNLISTEN *`) derruba o tokenizer pra string inteira mesmo com
    trechos ao lado (`CLOSE ALL`, `RESET ALL`) perfeitamente válidos
    sozinhos. Qualquer pedaço que também falhe sozinho e não bata o padrão
    estrito conhecido preserva a postura padrão: bloqueada."""
    chunks = [c.strip() for c in sql.split(";") if c.strip()]
    if not chunks:
        return Blocked("statement vazia")
    return _worst(_classify_chunk(chunk, original_exc, dialect) for chunk in chunks)


def _classify_chunk(chunk: str, original_exc: Exception, dialect: str = "postgres") -> object:
    try:
        sub_statements = [s for s in sqlglot.parse(chunk, dialect=_dialect(dialect)) if s is not None]
    except sqlglot.errors.SqlglotError:
        if _UNLISTEN_STAR_RE.match(chunk):
            return Normal()
        return Blocked(f"statement não interpretada pelo parser: {original_exc}")
    if not sub_statements:
        return Blocked("statement vazia")
    return _worst(_classify_one(s) for s in sub_statements)


# Comandos que o parser não modela (`exp.Command`) e que não alteram dados nem schema: sessão e
# inspeção, mandados pelos drivers ao conectar. `EXPLAIN ANALYZE` executa a statement e é
# classificado por ela (`_classify_explain`).
_SESSION_COMMANDS = {"SET", "SHOW", "RESET", "EXPLAIN", "DESCRIBE", "DESC", "USE"}
_DDL_COMMANDS = {"ALTER", "CREATE", "DROP", "TRUNCATE", "RENAME", "GRANT", "REVOKE", "COMMENT"}
_EXPLAINED_STATEMENT_RE = re.compile(r"\b(SELECT|WITH|INSERT|UPDATE|DELETE|MERGE|VALUES|TABLE|DROP|CREATE|ALTER|TRUNCATE)\b",
                                     re.IGNORECASE)


def _command_text(statement: exp.Command) -> tuple[str, str]:
    word = str(statement.this or "").upper()
    rest = statement.args.get("expression")
    rest_text = rest.name if isinstance(rest, exp.Literal) else str(rest or "")
    return word, rest_text


def _classify_command(statement: exp.Command):
    """O sqlglot cai em `Command` quando não entende a sintaxe (DDL de MySQL como `MODIFY
    COLUMN`, identificadores com crase, `CALL`, `PREPARE`...). Só sessão e inspeção passam como
    normais; DDL é bloqueada como DDL e o resto como não interpretado — postura padrão do módulo
    (achado da change agent-db-access-via-mcp-only: antes, todo `Command` passava como normal)."""
    word, rest = _command_text(statement)
    if word == "EXPLAIN":
        return _classify_explain(rest)
    if word == "SET":
        return _classify_set(rest)
    if word in _SESSION_COMMANDS:
        return Normal()
    if word in _DDL_COMMANDS:
        return Blocked(f"DDL ({word}) é sempre bloqueada pelo gate")
    return Blocked(f"comando {word or '?'} não interpretado pelo gate")


def _classify_explain(rest: str):
    """`EXPLAIN` só lê o plano; com `ANALYZE` executa a statement de verdade — vale a classe dela."""
    head = rest.split(None, 1)[0].upper() if rest.split() else ""
    options = rest[: rest.find(")") + 1].upper() if rest.lstrip().startswith("(") else ""
    if head != "ANALYZE" and "ANALYZE" not in options:
        return Normal()
    match = _EXPLAINED_STATEMENT_RE.search(rest)
    if match is None:
        return Blocked("EXPLAIN ANALYZE de statement não interpretada pelo gate")
    return classify(rest[match.start():])


_STRING_LITERAL_RE = re.compile(r"'(?:[^']|'')*'")
# `SET` que muda o servidor, outra conta ou a identidade da sessão — não é ajuste de sessão.
_SET_OUT_OF_SESSION_RE = re.compile(
    r"\b(GLOBAL|PERSIST|PERSIST_ONLY|PASSWORD|ROLE|AUTHORIZATION|SESSION_REPLICATION_ROLE)\b"
    r"|@@\s*(GLOBAL|PERSIST|PERSIST_ONLY)\b",
    re.IGNORECASE,
)


def _classify_set(text: str):
    """`SET` de sessão (search_path, NAMES, time zone…) é normal; `SET GLOBAL/PERSIST`,
    `SET PASSWORD`, `SET ROLE` e `SET SESSION AUTHORIZATION` são bloqueados. A busca ignora o
    conteúdo de literais: `SET application_name = 'global'` continua sendo de sessão."""
    match = _SET_OUT_OF_SESSION_RE.search(_STRING_LITERAL_RE.sub("''", text))
    if match is None:
        return Normal()
    return Blocked(f"SET {match.group(0).upper()} altera o servidor ou a identidade da sessão")


# Funções que alcançam além dos dados da conexão: arquivo e processo do servidor do banco,
# outros backends, configuração, outro banco (`dblink`) ou SQL arbitrário passado como texto.
# Casamento por prefixo do nome em minúsculas, sem schema.
_BLOCKED_FUNCTION_PREFIXES = (
    "pg_read_file", "pg_read_binary_file", "pg_read_server_files", "pg_ls_", "pg_stat_file",
    "pg_file_", "pg_logdir_ls", "pg_current_logfile", "lo_", "pg_terminate_backend",
    "pg_cancel_backend", "pg_sleep", "pg_reload_conf", "pg_rotate_logfile", "pg_switch_wal",
    "pg_create_restore_point", "pg_promote", "pg_backup_", "pg_start_backup", "pg_stop_backup",
    "pg_replication_", "pg_create_physical_replication_slot",
    "pg_create_logical_replication_slot", "pg_drop_replication_slot", "pg_logical_",
    "dblink", "query_to_xml", "cursor_to_xml", "table_to_xml", "schema_to_xml",
    "database_to_xml", "pg_import_system_collations",
)
# MySQL: nome exato (`sleep`/`benchmark` seguram a conexão; `load_file` lê arquivo do servidor).
# `external_query` (BigQuery) manda um SQL que o gate não vê para outro banco.
_BLOCKED_FUNCTION_NAMES = {"load_file", "sleep", "benchmark", "sys_exec", "sys_eval", "external_query"}
# Mexem em sequência: `setval` reposiciona (confirmável); `nextval` só avança (normal, mas é escrita).
_SEQUENCE_WRITE_FUNCTIONS = {"setval", "nextval"}
# Efeito só na sessão ou em trava consultiva: não escrevem dado, mas não são leitura pura.
_SESSION_EFFECT_PREFIXES = ("set_config", "pg_advisory_", "pg_try_advisory_", "pg_notify")


def _function_names(statement: exp.Expression):
    for node in statement.find_all(exp.Func):
        if isinstance(node, exp.Anonymous):
            yield str(node.name or "").lower()
        else:
            yield node.sql_name().lower()


def _is_blocked_function(name: str) -> bool:
    return name in _BLOCKED_FUNCTION_NAMES or name.startswith(_BLOCKED_FUNCTION_PREFIXES)


def _classify_functions(statement: exp.Expression):
    worst: object = Normal()
    for name in _function_names(statement):
        if _is_blocked_function(name):
            return Blocked(f"função {name}() alcança o servidor do banco e é bloqueada pelo gate")
        if name == "setval":
            worst = Confirmable("setval() reposiciona a sequência")
    return worst


def _classify_copy(statement: exp.Copy):
    """`COPY` só passa pelo fluxo do próprio cliente: `TO STDOUT` é leitura; `FROM STDIN` carrega
    em massa (confirmável); arquivo ou programa no servidor do banco é sempre bloqueado."""
    files = statement.args.get("files") or []
    target = files[0] if len(files) == 1 else None
    name = target.name.upper() if isinstance(target, exp.Identifier) and not target.quoted else ""
    loading = bool(statement.args.get("kind"))
    if name == "STDIN" and loading:
        return Confirmable("COPY FROM STDIN carrega dados em massa")
    if name == "STDOUT" and not loading:
        return Normal()
    return Blocked("COPY de/para arquivo ou programa do servidor é bloqueado pelo gate")


def _classify_merge(statement: exp.Merge):
    whens = statement.args.get("whens")
    for when in (whens.expressions if whens is not None else []):
        if not isinstance(when.args.get("then"), exp.Insert):
            return Confirmable("MERGE altera ou exclui todas as linhas casadas")
    return Normal()


def _classify_node(node: exp.Expression):
    """Classe de um nó isolado; `None` quando o nó não decide nada por si."""
    if isinstance(node, exp.Command):
        return _classify_command(node)
    key = node.key.lower()
    if key in DDL_KEYS:
        return Blocked(f"DDL ({key.upper()}) é sempre bloqueada pelo gate")
    if isinstance(node, exp.Set):
        return _classify_set(node.sql(dialect="postgres"))
    if isinstance(node, (exp.Delete, exp.Update)):
        where = node.args.get("where")
        if where is None:
            return Confirmable(f"{key.upper()} sem WHERE afeta a tabela inteira")
        if not _restrictive(where):
            return Confirmable("WHERE não restringe a operação a linhas específicas")
        return Normal()
    if isinstance(node, exp.Copy):
        return _classify_copy(node)
    if isinstance(node, _BULK_TRANSFER_TYPES):
        return Blocked("carga ou exportação em massa (LOAD DATA / EXPORT DATA) é bloqueada pelo gate")
    if isinstance(node, exp.Merge):
        return _classify_merge(node)
    if isinstance(node, exp.Insert) and node.args.get("overwrite"):
        return Confirmable("INSERT OVERWRITE substitui o conteúdo da tabela")
    if isinstance(node, exp.Select) and node.args.get("into") is not None:
        return Blocked("SELECT … INTO cria tabela (DDL) e é bloqueado pelo gate")
    return None


def _classify_one(statement: exp.Expression):
    """Pior classe entre todos os nós da árvore — CTEs e subqueries inclusive."""
    results = [r for r in (_classify_node(node) for node in statement.walk()) if r is not None]
    results.append(_classify_functions(statement))
    return _worst(results)


def _restrictive(where: exp.Where) -> bool:
    return _is_conjunctive_equality(where.this)


def _is_conjunctive_equality(node: exp.Expression) -> bool:
    node = node.unnest()
    if isinstance(node, exp.And):
        return _is_conjunctive_equality(node.this) and _is_conjunctive_equality(node.expression)
    if isinstance(node, exp.EQ):
        left, right = node.this, node.expression
        bounds = (exp.Literal, exp.Placeholder, exp.Parameter)
        for candidate, bound in ((left, right), (right, left)):
            if isinstance(candidate, exp.Column) and isinstance(bound, bounds) and _is_key_column(candidate):
                return True
        return False
    return False


def _is_key_column(column: exp.Column) -> bool:
    """Igualdade só é escopo de linha em coluna-chave (id, *_id)."""
    name = column.name.lower()
    return name == "id" or name.endswith("_id")


def is_read_only(sql: str, dialect: str = "postgres") -> tuple[bool, str]:
    """True se TODAS as statements são leitura pura (SELECT/EXPLAIN).
    Usado pelo MCP server de leitura — escritas via MCP são sempre recusadas."""
    try:
        statements = [s for s in sqlglot.parse(sql, dialect=_dialect(dialect)) if s is not None]
    except sqlglot.errors.SqlglotError as exc:
        return False, f"statement não interpretada: {exc}"
    if not statements:
        return False, "statement vazia"
    if has_executable_comment(sql):
        return False, _EXECUTABLE_COMMENT_REASON
    for statement in statements:
        if not isinstance(statement, (exp.Select, exp.Union)):
            return False, f"apenas leitura é permitida (recebido: {statement.key.upper()})"
        reason = _not_pure_read_reason(statement)
        if reason:
            return False, reason
    return True, ""


def _not_pure_read_reason(statement: exp.Expression) -> str:
    """Motivo pelo qual um SELECT não é leitura pura, ou "" se for. Um SELECT de topo pode
    escrever por CTE (`WITH d AS (DELETE …) SELECT`), por `INTO`, por função com efeito
    colateral ou travar linhas (`FOR UPDATE`)."""
    for node in statement.walk():
        if isinstance(node, _WRITE_TYPES) or isinstance(node, exp.Command) or node.key.lower() in DDL_KEYS:
            return f"apenas leitura é permitida (a consulta contém {node.key.upper()})"
        if isinstance(node, exp.Select) and node.args.get("into") is not None:
            return "apenas leitura é permitida (SELECT … INTO cria tabela)"
        if isinstance(node, exp.Select) and node.args.get("locks"):
            return "apenas leitura é permitida (a consulta trava linhas)"
    for name in _function_names(statement):
        if (_is_blocked_function(name) or name in _SEQUENCE_WRITE_FUNCTIONS
                or name.startswith(_SESSION_EFFECT_PREFIXES)):
            return f"apenas leitura é permitida (função {name}() tem efeito colateral)"
    if not isinstance(_classify_one(statement), Normal):
        return "apenas leitura é permitida"
    return ""


_ADDITIVE_CREATE_KINDS = {"TABLE", "SCHEMA", "INDEX", "VIEW", "SEQUENCE"}


def _is_additive_statement(statement: exp.Expression) -> bool:
    if isinstance(statement, exp.Create):
        kind = (statement.args.get("kind") or "").upper()
        return kind in _ADDITIVE_CREATE_KINDS and not statement.args.get("replace")
    if isinstance(statement, exp.Alter):
        actions = statement.args.get("actions") or []
        kind = (statement.args.get("kind") or "").upper()
        return kind == "TABLE" and bool(actions) and all(isinstance(a, exp.ColumnDef) for a in actions)
    return False


def is_additive_ddl(sql: str, dialect: str = "postgres") -> bool:
    """True se o texto contém DDL que só acrescenta (CREATE TABLE/SCHEMA/INDEX/VIEW/SEQUENCE
    sem OR REPLACE, ALTER TABLE … ADD COLUMN) e todo o resto do lote é `Normal`.

    Função à parte de `classify` (change agent-db-access-via-mcp-only, D5): a classificação
    continua `Blocked` para quem usa só `classify` (app gerada); quem libera DDL aditiva — o
    listener de origem agente em `read_write` e o MCP — consulta esta função explicitamente."""
    try:
        statements = [s for s in sqlglot.parse(sql, dialect=_dialect(dialect)) if s is not None]
    except sqlglot.errors.SqlglotError:
        return False
    if not statements:
        return False
    found = False
    for statement in statements:
        if _is_additive_statement(statement):
            found = True
        elif not isinstance(_classify_one(statement), Normal):
            return False
    return found


_WRITE_TYPES = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Copy)


def _statement_writes(statement: exp.Expression) -> bool:
    if isinstance(statement, exp.Command):
        # sessão/inspeção não escrevem; `EXPLAIN ANALYZE` executa a statement — conta como escrita
        word, rest = _command_text(statement)
        if word == "EXPLAIN" and "ANALYZE" in rest.upper():
            return True
        return not isinstance(_classify_command(statement), Normal)
    # a escrita pode estar em qualquer nível: CTE, subquery, corpo de INSERT … SELECT
    if any(isinstance(node, _WRITE_TYPES) for node in statement.walk()):
        return True
    if any(name in _SEQUENCE_WRITE_FUNCTIONS for name in _function_names(statement)):
        return True
    return not isinstance(_classify_one(statement), Normal)


def is_write(sql: str, dialect: str = "postgres") -> bool:
    """True se alguma statement do texto escreve: DML, `COPY`, `SELECT … INTO`, DDL, comandos
    que o parser não modela (exceto sessão/inspeção) ou texto que não dá para interpretar.

    Usado no listener de origem agente de uma conexão `read_only` (change
    agent-db-access-via-mcp-only, D6): recusa escrita sem barrar o `SET`/`SHOW`/`BEGIN` que os
    drivers mandam ao conectar."""
    if has_executable_comment(sql):
        return True
    try:
        statements = [s for s in sqlglot.parse(sql, dialect=_dialect(dialect)) if s is not None]
    except sqlglot.errors.SqlglotError:
        return not isinstance(classify(sql, dialect), Normal)
    if not statements:
        return True
    return any(_statement_writes(s) for s in statements)


def estimate_rows_sql(statement: exp.Expression) -> str | None:
    """SELECT count(*) equivalente para uma DELETE/UPDATE confirmável (dbgate)."""
    where = statement.args.get("where")
    table = statement.this
    if not isinstance(table, exp.Table):
        return None
    count = exp.select("count(*)").from_(table.copy())
    if where is not None:
        count = count.where(where.this.copy())
    return count.sql(dialect="postgres")
