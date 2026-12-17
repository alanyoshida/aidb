"""Seção de conexões de banco no AGENTS.md (change agent-db-access-via-mcp-only, D9)."""

import pytest

from appaiforge import auth, guidelines
from appaiforge.models import UserType
from appaiforge.services.connections import connections_agents_md_section
from appaiforge.services.systems import create_system


@pytest.fixture()
def editor(clean_db):
    return auth.create_user("agentsmd@conn.local", "pw", UserType.editor.value)


def test_sistema_sem_conexao_ativa_avisa_que_nao_ha_banco(editor):
    system = create_system(editor, "S", "agmd-vazio")
    section = connections_agents_md_section(system.id)
    assert "Nenhum banco" in section
    assert "ativar uma conexão" in section


def test_lista_conexoes_com_modo_e_regra_do_mcp(editor, active_connection):
    system = create_system(editor, "S", "agmd-conexoes")
    active_connection(system, "logistica", mode="read_write", description="Pedidos e entregas",
                      password="senha-que-nao-pode-vazar", host="db.secreto.interno")
    active_connection(system, "legado", kind="mysql", mode="read_only")
    active_connection(system, "novo", mode="schema_admin")
    section = connections_agents_md_section(system.id)

    assert "`logistica`" in section and "PostgreSQL" in section and "Pedidos e entregas" in section
    assert "`legado`" in section and "MySQL" in section
    assert "`novo`" in section
    # o que cada modo permite
    assert "somente-leitura" in section
    assert "DDL que só acrescenta" in section
    assert "DDL liberada" in section
    # a regra: só pelas ferramentas MCP
    assert "execute_sql" in section and "read_query" in section
    assert "psql" in section  # diz explicitamente que psql/scripts não funcionam
    # nada de credencial nem endereço
    assert "senha-que-nao-pode-vazar" not in section
    assert "db.secreto.interno" not in section


def test_agents_md_materializado_inclui_a_secao(editor, active_connection):
    system = create_system(editor, "S", "agmd-materializa")
    active_connection(system, "logistica")
    content = guidelines._agents_md(system)
    assert content.startswith(guidelines.current_content())
    assert "`logistica`" in content


def test_bigquery_ativo_ensina_a_app_a_usar_o_helper(editor, active_connection):
    """change bigquery-credential-out-of-app, task 3.2."""
    system = create_system(editor, "S", "agmd-bq")
    active_connection(system, "dados", kind="bigquery", host="proj", port=0, database="ds",
                      username="sa@proj.iam.gserviceaccount.com", password='{"private_key": "segredo-bq"}')
    section = connections_agents_md_section(system.id)
    assert "### BigQuery na app (`dados`)" in section
    assert "portal_templates/bigquery_client.py" in section
    assert "bigquery_engine" in section and "create_bqstorage_client=False" in section
    assert "não conecta mais" in section  # migração de app antiga
    assert "segredo-bq" not in section and "proj" not in section.replace("projeto", "")


def test_sem_bigquery_nao_fala_do_helper(editor, active_connection):
    system = create_system(editor, "S", "agmd-sem-bq")
    active_connection(system, "logistica")
    assert "BigQuery na app" not in connections_agents_md_section(system.id)
