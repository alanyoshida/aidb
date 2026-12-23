"""SQL embutido em comandos de bash: todos os trechos contam (pentest A-34)."""

import pytest

from appaiforge import gate


@pytest.mark.parametrize("command, expected", [
    ('psql -c "SELECT 1" && psql -c "DROP TABLE clientes"', gate.GateClass.BLOCKED),
    ('psql -c "SELECT 1" -c "DELETE FROM clientes"', gate.GateClass.CONFIRMABLE),
    ("psql -c 'SELECT 1' -c 'TRUNCATE clientes'", gate.GateClass.BLOCKED),
    ('echo "SELECT 1" | psql; psql <<< DROP TABLE clientes', gate.GateClass.BLOCKED),
    ('psql -c "SELECT 1"', gate.GateClass.NORMAL),
    ('psql -c "SELECT 1" -c "SELECT 2"', gate.GateClass.NORMAL),
])
def test_pior_classe_entre_os_trechos(command, expected):
    sql = gate.extract_sql(command)
    assert sql is not None
    assert gate.classify_sql(sql)[0] is expected


def test_comando_sem_sql_devolve_none():
    assert gate.extract_sql("ls -la /workspace") is None
