"""Provisionamento pelo alias (change add-db-manager-role, task 5.1, design D6): o mesmo leitor
de conexões vigentes alimenta o manifesto do sidecar, o `DATABASE_URL_<ALIAS>`, a config do
opencode e a do Claude Code. Conexão autorizada e inativa não aparece em nenhum deles."""

import json

import pytest

from appaiforge import auth
from appaiforge.db import session_scope
from appaiforge.models import DbConnectionGrant, UserType
from appaiforge.provisioning import (
    _connection_env,
    db_connections_manifest,
    write_claude_code_config,
    write_opencode_config,
)
from appaiforge.services.systems import create_system


@pytest.fixture()
def editor(clean_db):
    return auth.create_user("alias@prov.local", "pw", UserType.editor.value)


def _artifacts(system, tmp_path) -> dict:
    manifest = db_connections_manifest(system.id)
    env = _connection_env(system.id, manifest)
    oc_dir, cc_dir = tmp_path / "oc", tmp_path / "cc"
    write_opencode_config(system, str(oc_dir), manifest)
    write_claude_code_config(system, str(cc_dir), manifest)
    opencode = json.loads((oc_dir / "opencode.json").read_text())
    cc_path = cc_dir / "mcp-servers.json"
    claude = json.loads(cc_path.read_text())["mcpServers"] if cc_path.exists() else {}
    return {"manifest": manifest, "env": env, "opencode": opencode["mcp"], "claude": claude}


def test_mesma_conexao_com_aliases_diferentes_em_dois_sistemas(editor, tmp_path, active_connection):
    x = create_system(editor, "X", "alias-x")
    y = create_system(editor, "Y", "alias-y")
    conn_id = active_connection(x, "vendas", name="Vendas prod")
    with session_scope() as s:
        s.add(DbConnectionGrant(connection_id=conn_id, system_id=y.id, max_mode="read_write",
                                mode="read_write", active=True, alias="erp", alias_key="ERP"))
    ax, ay = _artifacts(x, tmp_path / "x"), _artifacts(y, tmp_path / "y")
    assert set(ax["env"]) == {"DATABASE_URL_VENDAS"} and set(ay["env"]) == {"DATABASE_URL_ERP"}
    assert [m["name"] for m in ax["manifest"]] == ["vendas"]
    assert [m["name"] for m in ay["manifest"]] == ["erp"]
    assert list(ax["opencode"]) == ["vendas"] and list(ay["claude"]) == ["erp"]
    dump = json.dumps([ax, ay])
    assert "Vendas prod" not in dump  # o nome do catálogo não chega ao container


def test_conexao_autorizada_e_inativa_nao_aparece(editor, tmp_path, active_connection):
    x = create_system(editor, "X", "alias-inativa")
    active_connection(x, "ligada")
    conn_off = active_connection(x, "desligada")
    with session_scope() as s:
        s.query(DbConnectionGrant).filter_by(connection_id=conn_off).update({"active": False})
    art = _artifacts(x, tmp_path)
    assert set(art["env"]) == {"DATABASE_URL_LIGADA"}
    assert [m["name"] for m in art["manifest"]] == ["ligada"]
    assert list(art["opencode"]) == ["ligada"] and list(art["claude"]) == ["ligada"]
    assert "desligada" not in json.dumps(art)


def test_manifesto_leva_o_modo_vigente(editor, active_connection):
    x = create_system(editor, "X", "alias-modo")
    active_connection(x, "ddl", mode="schema_admin")
    active_connection(x, "leitura", mode="read_only")
    modes = {m["name"]: m["mode"] for m in db_connections_manifest(x.id)}
    assert modes == {"ddl": "schema_admin", "leitura": "read_only"}


def test_sem_conexao_ativa_nao_ha_artefato(editor, tmp_path):
    x = create_system(editor, "X", "alias-vazio")
    art = _artifacts(x, tmp_path)
    assert art == {"manifest": [], "env": {}, "opencode": {}, "claude": {}}


def test_rotulo_da_ferramenta_leva_descricao_e_modo(editor, tmp_path, active_connection):
    """Spec "Contexto da conexão exposto ao agente" (task 6.4)."""
    x = create_system(editor, "X", "alias-rotulo")
    active_connection(x, "ddl", mode="schema_admin", description="Banco novo")
    active_connection(x, "leitura", mode="read_only")
    active_connection(x, "normal", mode="read_write")
    art = _artifacts(x, tmp_path)
    assert set(art["opencode"]) == {"ddl [Banco novo] (DDL liberada)", "leitura (somente-leitura)", "normal"}
    modes = {m["name"]: m["mode"] for m in art["manifest"]}
    assert modes == {"ddl": "schema_admin", "leitura": "read_only", "normal": "read_write"}
    by_name = {m["name"]: m for m in art["manifest"]}
    assert art["opencode"]["ddl [Banco novo] (DDL liberada)"]["url"].endswith(f":{by_name['ddl']['mcp_port']}/mcp")
    assert art["claude"]["ddl"]["url"] == art["opencode"]["ddl [Banco novo] (DDL liberada)"]["url"]


def test_bigquery_app_recebe_gateway_sem_a_chave_e_agente_so_o_mcp(editor, tmp_path, active_connection):
    """change bigquery-credential-out-of-app, D4/D6: a chave da Service Account só vai ao manifesto
    do sidecar; a app recebe a URL sem credencial e o endereço do gateway, o agente só o MCP."""
    x = create_system(editor, "X", "alias-bq")
    active_connection(x, "dados", kind="bigquery", host="proj", port=0, database="ds",
                      username="sa@proj.iam.gserviceaccount.com", password='{"private_key": "segredo-bq"}')
    art = _artifacts(x, tmp_path)
    (bq,) = art["manifest"]
    assert bq["name"] == "dados" and "agent_port" not in bq
    assert art["env"] == {
        "DATABASE_URL_DADOS": "bigquery://proj/ds?user_supplied_client=True",
        "BIGQUERY_ENDPOINT_DADOS": f"http://127.0.0.1:{bq['app_port']}",
    }
    assert "credentials_base64" in bq["dsn"]  # a chave fica no sidecar
    assert set(art["opencode"]) == {"dados"} and set(art["claude"]) == {"dados"}
    system_side = json.dumps([art["env"], art["opencode"], art["claude"]])
    assert "credentials_base64" not in system_side and "segredo-bq" not in system_side
    agent_side = json.dumps([art["opencode"], art["claude"]])
    assert "bigquery://" not in agent_side and str(bq["app_port"]) not in agent_side


def test_portas_em_pares_distintas_com_bigquery_no_meio(editor, tmp_path, active_connection):
    """O gateway do BigQuery ocupa a `app_port` de um par da sequência do proxy; as portas de
    todas as conexões seguem distintas e cada Postgres/MySQL mantém o par agente/app."""
    x = create_system(editor, "X", "alias-bq-meio")
    active_connection(x, "vendas")
    active_connection(x, "dados", kind="bigquery", host="proj", port=0, database="ds",
                      username="sa@proj.iam.gserviceaccount.com", password="{}")
    active_connection(x, "estoque")
    art = _artifacts(x, tmp_path)
    ports = [p for m in art["manifest"] for k, p in m.items() if k.endswith("_port")]
    assert len(ports) == len(set(ports))
    for m in art["manifest"]:
        if m["kind"] != "bigquery":
            assert m["app_port"] == m["agent_port"] + 1
            assert art["env"][f"DATABASE_URL_{m['name'].upper()}"].endswith(f"127.0.0.1:{m['app_port']}/{m['database']}")
