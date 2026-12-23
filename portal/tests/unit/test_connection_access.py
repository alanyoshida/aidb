"""Unitários de autorização e ativação (change add-db-manager-role, grupo 4; spec
db-connection-access). As conexões são gravadas direto no catálogo, sem teste de rede, e o
reprovisionamento vira um registro em memória (`refreshes`)."""

import json

import pytest

from appaiforge import auth
from appaiforge.db import session_scope
from appaiforge.models import DbConnection, User, UserType
from appaiforge.rbac import can_access_system
from appaiforge.services import audit, connections, directory
from appaiforge.services.systems import create_system

SA_JSON = json.dumps({"type": "service_account", "client_email": "sa@proj.iam.gserviceaccount.com"})


@pytest.fixture()
def refreshes(monkeypatch):
    calls: list[list[str]] = []
    monkeypatch.setattr(connections, "_refresh_systems", lambda ids: calls.append(list(dict.fromkeys(ids))))
    return calls


@pytest.fixture()
def ctx(clean_db, refreshes):
    admin = auth.create_user("admin@acc.local", "pw", UserType.admin.value)
    owner = auth.create_user("dono@acc.local", "pw", UserType.editor.value)
    other = auth.create_user("outro@acc.local", "pw", UserType.editor.value)
    dba = auth.create_user("dba@acc.local", "pw", UserType.app_user.value)
    with session_scope() as s:
        s.get(User, dba.id).db_manager = True
    dba.db_manager = True
    x = create_system(owner, "Sistema X", "acc-x")
    y = create_system(other, "Sistema Y", "acc-y")
    z = create_system(other, "Sistema Z", "acc-z")
    return {"admin": admin, "owner": owner, "other": other, "dba": dba, "x": x, "y": y, "z": z}


def _conn(name="Vendas prod", kind="postgres") -> str:
    with session_scope() as s:
        conn = DbConnection(name=name, kind=kind, host="db", port=5432, database="vendas", username="app",
                            password_encrypted=connections.encrypt_secret(SA_JSON if kind == "bigquery" else "pw"))
        s.add(conn)
        s.flush()
        return conn.id


def _grant(ctx, conn_id, system, mode="read_write", alias=None, **kw) -> str:
    alias = connections.suggest_alias_for(conn_id, system.id) if alias is None else alias
    return connections.grant_connection(conn_id, system.id, alias, mode, actor=ctx["dba"], **kw)["grant_id"]


def _view(system, grant_id):
    return next(c for c in connections.list_system_connections(system.id) if c["grant_id"] == grant_id)


# --- Autorização de conexão por sistema ---

def test_autorizada_aparece_inativa(ctx):
    grant = _grant(ctx, _conn(), ctx["x"])
    view = _view(ctx["x"], grant)
    assert view["active"] is False and view["name"] == "Vendas prod"
    assert connections.active_connections(ctx["x"].id) == []


def test_mesma_conexao_para_dois_sistemas_independentes(ctx):
    conn = _conn()
    gx = _grant(ctx, conn, ctx["x"], "read_only")
    gy = _grant(ctx, conn, ctx["y"], "read_write")
    assert _view(ctx["x"], gx)["mode"] == "read_only"
    assert _view(ctx["y"], gy)["mode"] == "read_write"


def test_autorizacao_duplicada_recusada(ctx):
    conn = _conn()
    _grant(ctx, conn, ctx["x"])
    with pytest.raises(connections.GrantExists):
        _grant(ctx, conn, ctx["x"])


def test_quem_nao_gere_o_catalogo_nao_autoriza(ctx):
    with pytest.raises(PermissionError):
        connections.grant_connection(_conn(), ctx["x"].id, "vendas", actor=ctx["owner"])


def test_db_manager_autoriza_para_sistema_proprio(ctx):
    directory.set_db_manager(ctx["owner"].email, True, ctx["admin"])
    owner = auth.resolve_principal(auth.create_session(ctx["owner"].id))
    connections.grant_connection(_conn(), ctx["x"].id, "vendas", actor=owner)
    assert len(connections.list_system_connections(ctx["x"].id)) == 1


# --- Sistemas visíveis ao autorizar ---

def test_db_manager_ve_todos_os_sistemas_so_com_nome_slug_e_dono(ctx):
    systems = connections.list_systems_for_grant()
    assert [s["slug"] for s in systems] == ["acc-x", "acc-y", "acc-z"]
    assert set(systems[0]) == {"id", "slug", "name", "owner_email"}
    assert systems[0]["owner_email"] == "dono@acc.local"


def test_db_manager_nao_entra_no_sistema_alheio(ctx):
    _grant(ctx, _conn(), ctx["x"])
    assert not can_access_system(ctx["dba"], ctx["x"].id)


# --- Modo de acesso por autorização ---

def test_modo_padrao_read_write(ctx):
    grant = connections.grant_connection(_conn(), ctx["x"].id, "vendas", actor=ctx["dba"])["grant_id"]
    assert _view(ctx["x"], grant)["mode"] == "read_write"


def test_dono_nao_altera_modo_nem_alias(ctx):
    grant = _grant(ctx, _conn(), ctx["x"], "read_only", alias="vendas")
    with pytest.raises(PermissionError):
        connections.set_mode(grant, "read_write", actor=ctx["owner"])
    with pytest.raises(PermissionError):
        connections.set_alias(grant, "erp", actor=ctx["owner"])
    view = _view(ctx["x"], grant)
    assert (view["mode"], view["alias"]) == ("read_only", "vendas")


def test_sem_autor_nada_e_autorizado(ctx):
    conn = _conn()
    with pytest.raises(PermissionError):
        connections.grant_connection(conn, ctx["x"].id, "vendas")
    grant = _grant(ctx, conn, ctx["x"])
    for action in (lambda: connections.set_mode(grant, "read_only"), lambda: connections.set_alias(grant, "erp"),
                   lambda: connections.revoke_grant(grant), lambda: connections.activate(ctx["x"], grant)):
        with pytest.raises(PermissionError):
            action()


def test_db_manager_que_perdeu_a_capacidade_nao_autoriza(ctx):
    with session_scope() as s:
        s.get(User, ctx["dba"].id).db_manager = False
    assert ctx["dba"].db_manager  # o retrato que a página aberta guarda
    with pytest.raises(PermissionError):
        _grant(ctx, _conn(), ctx["x"])


def test_teto_antigo_acompanha_o_modo(ctx):
    """A versão anterior do portal ainda lê `max_mode` (design D5)."""
    from appaiforge.models import DbConnectionGrant

    grant = _grant(ctx, _conn(), ctx["x"], "read_only")
    connections.set_mode(grant, "schema_admin", actor=ctx["dba"])
    with session_scope() as s:
        row = s.get(DbConnectionGrant, grant)
        assert row.max_mode == row.mode == "schema_admin"


def test_modo_desconhecido_recusado(ctx):
    with pytest.raises(connections.InvalidMode):
        _grant(ctx, _conn(), ctx["x"], "superuser")


# --- Modos de acesso disponíveis para BigQuery ---

def test_bigquery_sem_schema_admin(ctx):
    conn = _conn("BQ", "bigquery")
    with pytest.raises(connections.InvalidMode, match="BigQuery"):
        _grant(ctx, conn, ctx["x"], "schema_admin")
    grant = _grant(ctx, conn, ctx["x"], "read_write")
    assert connections.modes_for("bigquery") == ("read_only", "read_write")
    with pytest.raises(connections.InvalidMode, match="BigQuery"):
        connections.set_mode(grant, "schema_admin", actor=ctx["dba"])


# --- Ativação pelo dono do sistema ---

def test_dono_ativa_e_conexao_e_entregue(ctx, refreshes):
    grant = _grant(ctx, _conn(), ctx["x"], "read_only", alias="vendas")
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    [active] = connections.active_connections(ctx["x"].id)
    assert active.alias == "vendas" and active.mode == "read_only" and active.env_name == "VENDAS"
    assert refreshes == [[ctx["x"].id]]


def test_dono_desativa_e_autorizacao_continua(ctx, refreshes):
    grant = _grant(ctx, _conn(), ctx["x"])
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    connections.deactivate(ctx["x"], grant, actor=ctx["owner"])
    assert connections.active_connections(ctx["x"].id) == []
    assert _view(ctx["x"], grant)["active"] is False
    assert refreshes[-1] == [ctx["x"].id]


def test_membro_de_grupo_nao_ativa(ctx):
    grant = _grant(ctx, _conn(), ctx["x"])
    directory.create_group("time-x", actor=ctx["admin"])
    directory.add_member("time-x", ctx["other"].email, actor=ctx["admin"])
    directory.link_group_to_system("time-x", "acc-x", actor=ctx["admin"])
    assert can_access_system(ctx["other"], ctx["x"].id)
    with pytest.raises(PermissionError):
        connections.activate(ctx["x"], grant, actor=ctx["other"])


def test_admin_ativa_em_qualquer_sistema(ctx):
    grant = _grant(ctx, _conn(), ctx["x"])
    connections.activate(ctx["x"], grant, actor=ctx["admin"])
    assert connections.active_connections(ctx["x"].id)


def test_autorizacao_de_outro_sistema_nao_e_ativavel(ctx):
    grant_y = _grant(ctx, _conn(), ctx["y"])
    with pytest.raises(connections.NotFound):
        connections.activate(ctx["x"], grant_y, actor=ctx["owner"])


# --- Alias definido na autorização ---

@pytest.mark.parametrize(("name", "expected"), [
    ("vendas-prod", "vendas-prod"),
    ("Estoque legado", "estoque-legado"),
    ("Produção — Vendas (2026)", "producao-vendas-2026"),
    ("***", "banco"),
])
def test_alias_sugerido_ja_vem_no_formato_aceito(ctx, name, expected):
    conn = _conn(name)
    assert connections.suggest_alias_for(conn, ctx["x"].id) == expected
    grant = _grant(ctx, conn, ctx["x"])
    assert _view(ctx["x"], grant)["alias"] == expected


def test_sugestao_ja_em_uso_ganha_sufixo(ctx):
    _grant(ctx, _conn("Vendas"), ctx["x"])
    other = _conn("vendas ")
    assert connections.suggest_alias_for(other, ctx["x"].id) == "vendas-2"
    assert connections.suggest_alias_for(other, ctx["y"].id) == "vendas"


def test_alias_em_uso_ou_mesma_variavel_recusado_mesmo_desligada(ctx):
    _grant(ctx, _conn("A"), ctx["x"], alias="vendas-db")
    for i, alias in enumerate(("vendas-db", "VENDAS_DB")):
        with pytest.raises(connections.AliasTaken):
            _grant(ctx, _conn(f"B{i}"), ctx["x"], alias=alias)
    other = _grant(ctx, _conn("C"), ctx["x"], alias="erp")
    with pytest.raises(connections.AliasTaken):
        connections.set_alias(other, "vendas_db", actor=ctx["dba"])


@pytest.mark.parametrize("alias", ["", "   ", "com espaço", "acentuação", "a/b", "x" * 121])
def test_alias_invalido_recusado(ctx, alias):
    with pytest.raises(connections.InvalidAlias):
        _grant(ctx, _conn(), ctx["x"], alias=alias)


def test_alias_muda_so_com_a_conexao_desligada(ctx):
    grant = _grant(ctx, _conn(), ctx["x"], alias="vendas")
    assert connections.set_alias(grant, "erp", actor=ctx["dba"]) == "erp"
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    with pytest.raises(connections.InvalidAlias):
        connections.set_alias(grant, "outro", actor=ctx["dba"])
    assert _view(ctx["x"], grant)["alias"] == "erp"


def test_desligar_e_ligar_preserva_alias_e_variavel(ctx):
    grant = _grant(ctx, _conn(), ctx["x"], alias="vendas")
    for _ in range(2):
        connections.activate(ctx["x"], grant, actor=ctx["owner"])
        assert connections.active_connections(ctx["x"].id)[0].env_name == "VENDAS"
        connections.deactivate(ctx["x"], grant, actor=ctx["owner"])
        assert _view(ctx["x"], grant)["alias"] == "vendas"


def _force_alias(grant_id: str, alias: str) -> None:
    from appaiforge.models import DbConnectionGrant

    with session_scope() as s:
        row = s.get(DbConnectionGrant, grant_id)
        row.alias, row.alias_key = alias, connections.env_key(alias)


def test_alias_antigo_fora_do_formato_liga_com_a_mesma_variavel(ctx):
    """Aliases anteriores ao formato de hoje (ex.: `Estoque legado`, com espaço) continuam valendo."""
    grant = _grant(ctx, _conn(), ctx["x"])
    _force_alias(grant, "Estoque legado")
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    assert connections.active_connections(ctx["x"].id)[0].env_name == "ESTOQUE_LEGADO"


def test_alias_repetido_herdado(ctx):
    a, b = _conn("A"), _conn("B")
    first, second = _grant(ctx, a, ctx["x"]), _grant(ctx, b, ctx["x"])
    _force_alias(first, "vendas")
    _force_alias(second, "VENDAS")
    assert connections.list_grants(a)[0]["repeated_alias"] and connections.list_grants(b)[0]["repeated_alias"]
    connections.activate(ctx["x"], first, actor=ctx["owner"])
    with pytest.raises(connections.AliasTaken, match="quem gere os bancos"):
        connections.activate(ctx["x"], second, actor=ctx["owner"])
    connections.set_alias(second, "estoque", actor=ctx["dba"])
    assert not connections.list_grants(a)[0]["repeated_alias"]
    connections.activate(ctx["x"], second, actor=ctx["owner"])


def test_mesma_conexao_com_aliases_diferentes(ctx):
    conn = _conn()
    gx = _grant(ctx, conn, ctx["x"], alias="vendas")
    gy = _grant(ctx, conn, ctx["y"], alias="erp")
    connections.activate(ctx["x"], gx, actor=ctx["owner"])
    connections.activate(ctx["y"], gy, actor=ctx["other"])
    assert connections.active_connections(ctx["x"].id)[0].env_name == "VENDAS"
    assert connections.active_connections(ctx["y"].id)[0].env_name == "ERP"


# --- Mudança de modo com efeito imediato ---

def test_modo_elevado_vale_na_hora_sem_acao_do_dono(ctx, refreshes):
    grant = _grant(ctx, _conn(), ctx["x"], "read_only")
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    refreshes.clear()
    assert connections.set_mode(grant, "read_write", actor=ctx["dba"]) == {"applied": True}
    assert connections.active_connections(ctx["x"].id)[0].mode == "read_write"
    assert refreshes == [[ctx["x"].id]]
    assert connections.list_notices(ctx["x"].id) == []


def test_modo_reduzido_vale_na_hora(ctx, refreshes):
    grant = _grant(ctx, _conn(), ctx["x"], "schema_admin")
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    refreshes.clear()
    assert connections.set_mode(grant, "read_write", actor=ctx["dba"]) == {"applied": True}
    assert connections.active_connections(ctx["x"].id)[0].mode == "read_write"
    assert _view(ctx["x"], grant)["schema_admin_since"] is None
    assert refreshes == [[ctx["x"].id]]


def test_modo_de_conexao_desligada_vale_ao_ligar(ctx, refreshes):
    grant = _grant(ctx, _conn(), ctx["x"])
    refreshes.clear()
    assert connections.set_mode(grant, "read_only", actor=ctx["dba"]) == {"applied": False}
    assert refreshes == []
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    assert connections.active_connections(ctx["x"].id)[0].mode == "read_only"


# --- Indicação de DDL liberada ---

def test_selo_de_ddl_nos_dois_lados_e_some_ao_rebaixar(ctx):
    conn = _conn()
    grant = _grant(ctx, conn, ctx["x"], "schema_admin")
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    since_owner = _view(ctx["x"], grant)["schema_admin_since"]
    since_dba = connections.list_grants(conn)[0]["schema_admin_since"]
    assert since_owner and since_owner == since_dba
    connections.set_mode(grant, "read_write", actor=ctx["dba"])
    assert _view(ctx["x"], grant)["schema_admin_since"] is None
    assert connections.list_grants(conn)[0]["schema_admin_since"] is None


def test_selo_some_ao_desativar(ctx):
    grant = _grant(ctx, _conn(), ctx["x"], "schema_admin")
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    connections.deactivate(ctx["x"], grant, actor=ctx["owner"])
    assert _view(ctx["x"], grant)["schema_admin_since"] is None


# --- Confirmação ao conceder schema_admin em conexão compartilhada ---

def test_schema_admin_em_conexao_compartilhada_pede_confirmacao(ctx):
    conn = _conn()
    _grant(ctx, conn, ctx["y"])
    _grant(ctx, conn, ctx["z"])
    with pytest.raises(connections.NeedsConfirmation) as exc:
        _grant(ctx, conn, ctx["x"], "schema_admin")
    assert [s["slug"] for s in exc.value.systems] == ["acc-y", "acc-z"]
    grant = _grant(ctx, conn, ctx["x"], "schema_admin", confirmed=True)
    assert _view(ctx["x"], grant)["mode"] == "schema_admin"


def test_elevar_modo_em_conexao_compartilhada_pede_confirmacao(ctx):
    conn = _conn()
    _grant(ctx, conn, ctx["y"])
    grant = _grant(ctx, conn, ctx["x"])
    with pytest.raises(connections.NeedsConfirmation):
        connections.set_mode(grant, "schema_admin", actor=ctx["dba"])
    connections.set_mode(grant, "schema_admin", actor=ctx["dba"], confirmed=True)


def test_schema_admin_em_conexao_de_um_sistema_nao_pede_confirmacao(ctx):
    grant = _grant(ctx, _conn(), ctx["x"], "schema_admin")
    assert _view(ctx["x"], grant)["mode"] == "schema_admin"


# --- Revogação imediata ---

def test_revogacao_de_conexao_ativa(ctx, refreshes):
    grant = _grant(ctx, _conn(), ctx["x"])
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    refreshes.clear()
    assert connections.revoke_grant(grant, actor=ctx["dba"]) == {"rotate_key": False}
    assert connections.active_connections(ctx["x"].id) == []
    assert connections.list_system_connections(ctx["x"].id) == []
    assert refreshes == [[ctx["x"].id]]


def test_revogacao_nao_afeta_outros_sistemas(ctx, refreshes):
    conn = _conn()
    gx = _grant(ctx, conn, ctx["x"])
    gy = _grant(ctx, conn, ctx["y"])
    connections.activate(ctx["x"], gx, actor=ctx["owner"])
    connections.activate(ctx["y"], gy, actor=ctx["other"])
    refreshes.clear()
    connections.revoke_grant(gx, actor=ctx["dba"])
    assert connections.active_connections(ctx["y"].id)
    assert refreshes == [[ctx["x"].id]]


def test_revogacao_de_conexao_inativa(ctx, refreshes):
    grant = _grant(ctx, _conn(), ctx["x"])
    refreshes.clear()
    connections.revoke_grant(grant, actor=ctx["dba"])
    assert connections.list_system_connections(ctx["x"].id) == []
    assert refreshes == []
    assert connections.list_notices(ctx["x"].id) == []


def test_dono_nao_revoga(ctx):
    grant = _grant(ctx, _conn(), ctx["x"])
    with pytest.raises(PermissionError):
        connections.revoke_grant(grant, actor=ctx["owner"])


# --- Aviso de rotação de chave ao revogar BigQuery ---

def test_revogar_bigquery_ativo_pede_rotacao(ctx):
    grant = _grant(ctx, _conn("BQ", "bigquery"), ctx["x"])
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    assert connections.revoke_grant(grant, actor=ctx["dba"]) == {"rotate_key": True}


def test_revogar_bigquery_nunca_ativado_sem_aviso(ctx):
    grant = _grant(ctx, _conn("BQ", "bigquery"), ctx["x"])
    assert connections.revoke_grant(grant, actor=ctx["dba"]) == {"rotate_key": False}


def test_excluir_bigquery_ativo_pede_rotacao(ctx):
    conn = _conn("BQ", "bigquery")
    grant = _grant(ctx, conn, ctx["x"])
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    assert connections.delete_connection(conn, actor=ctx["dba"], confirmed=True)["rotate_key"] is True


# --- Aviso ao dono sobre revogação e rebaixamento ---

def test_aviso_de_revogacao(ctx):
    grant = _grant(ctx, _conn(), ctx["x"])
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    connections.revoke_grant(grant, actor=ctx["dba"])
    [notice] = connections.list_notices(ctx["x"].id)
    assert notice["kind"] == "revoked" and notice["alias"] == "vendas-prod"
    assert notice["actor_email"] == "dba@acc.local" and notice["created_at"]


def test_aviso_de_rebaixamento(ctx):
    grant = _grant(ctx, _conn(), ctx["x"], "schema_admin")
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    connections.set_mode(grant, "read_write", actor=ctx["dba"])
    [notice] = connections.list_notices(ctx["x"].id)
    assert notice["kind"] == "mode_lowered" and "Leitura e escrita" in notice["detail"]


def test_dono_dispensa_o_aviso(ctx):
    grant = _grant(ctx, _conn(), ctx["x"])
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    connections.revoke_grant(grant, actor=ctx["dba"])
    [notice] = connections.list_notices(ctx["x"].id)
    with pytest.raises(PermissionError):
        connections.dismiss_notice(ctx["x"], notice["id"], actor=ctx["other"])
    connections.dismiss_notice(ctx["x"], notice["id"], actor=ctx["owner"])
    assert connections.list_notices(ctx["x"].id) == []


def test_mudanca_sem_efeito_nao_gera_aviso(ctx):
    g1 = _grant(ctx, _conn("A"), ctx["x"])
    connections.revoke_grant(g1, actor=ctx["dba"])
    g2 = _grant(ctx, _conn("B"), ctx["x"], "schema_admin")
    connections.set_mode(g2, "read_write", actor=ctx["dba"])
    assert connections.list_notices(ctx["x"].id) == []


# --- Auditoria (task 4.6) ---

def test_auditoria_de_autorizacao_e_ativacao(ctx):
    conn = _conn()
    grant = _grant(ctx, conn, ctx["x"], "read_only", alias="erp")
    connections.set_alias(grant, "vendas", actor=ctx["dba"])
    connections.set_mode(grant, "schema_admin", actor=ctx["dba"])
    connections.activate(ctx["x"], grant, actor=ctx["owner"])
    connections.deactivate(ctx["x"], grant, actor=ctx["owner"])
    connections.revoke_grant(grant, actor=ctx["dba"])
    entries = audit.list_by_system(ctx["x"].id)
    by_action = {e["action"]: e for e in entries}
    assert by_action["conn.grant"]["actor_email"] == "dba@acc.local"
    assert by_action["conn.grant"]["details"] == {"name": "Vendas prod", "alias": "erp", "mode": "read_only"}
    assert by_action["conn.activate"]["actor_email"] == "dono@acc.local"
    assert by_action["conn.activate"]["details"] == {"alias": "vendas", "mode": "schema_admin"}
    assert by_action["conn.mode"]["details"]["new"] == "schema_admin"
    assert by_action["conn.mode"]["actor_email"] == "dba@acc.local"
    assert by_action["conn.alias"]["details"]["new"] == "vendas"
    assert {"conn.deactivate", "conn.revoke"} <= set(by_action)
