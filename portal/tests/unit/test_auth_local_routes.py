"""Principal, sessão e login local por rota HTTP (change add-oidc-sso, tasks 2.1/2.2)."""

from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from appaiforge import auth
from appaiforge.auth_routes import login_url, rate_limiter, router, safe_next
from appaiforge.models import UserType


@pytest.fixture()
def client(clean_db):
    app = FastAPI()
    app.include_router(router)
    rate_limiter.reset()
    return TestClient(app)


# --- Principal (2.1) ---

def test_principal_local_vem_do_banco(clean_db):
    user = auth.create_user("ed@t.local", "pw", "editor")
    p = auth.resolve_principal(auth.authenticate("ed@t.local", "pw"))
    assert p.id == user.id and p.type == UserType.editor and p.is_editor
    assert p.group_names is None  # pertença pelo banco
    assert p.auth_method == "local" and not p.break_glass


def test_principal_oidc_vem_do_snapshot(clean_db):
    # usuário-sombra com tipo app_user persistido, mas o snapshot do token diz admin
    user = auth.create_user("sso@t.local", "pw", "app_user")
    token = auth.create_session(
        user.id, auth_method="oidc", user_type="admin", groups=["financeiro"],
        ttl=timedelta(hours=1),
    )
    p = auth.resolve_principal(token)
    assert p.type == UserType.admin and p.is_admin
    assert p.group_names == ("financeiro",)
    assert p.auth_method == "oidc"


def test_sessao_expirada_ou_usuario_inativo(clean_db):
    user = auth.create_user("x@t.local", "pw", "editor")
    expired = auth.create_session(user.id, ttl=timedelta(seconds=-1))
    assert auth.resolve_principal(expired) is None
    from appaiforge.services.directory import set_user_active

    token = auth.authenticate("x@t.local", "pw")
    set_user_active("x@t.local", False)
    assert auth.resolve_principal(token) is None


def test_login_local_recusado_no_modo_oidc_para_usuario_comum(clean_db, monkeypatch):
    auth.create_user("comum@t.local", "pw", "editor")
    monkeypatch.setenv("APPAIFORGE_AUTH_MODE", "oidc")
    from appaiforge.config import get_settings

    get_settings.cache_clear()
    with pytest.raises(auth.LoginRejected):
        auth.authenticate("comum@t.local", "pw")


# --- next saneado (2.2) ---

@pytest.mark.parametrize("raw,expected", [
    ("/systems/abc", "/systems/abc"),
    ("/apps/erp/relatorios?mes=3", "/apps/erp/relatorios?mes=3"),
    ("//evil.example", "/"),
    ("/\\evil.example", "/"),
    ("https://evil.example/x", "/"),
    ("javascript:alert(1)", "/"),
    ("", "/"),
    (None, "/"),
    ("/ok\r\nSet-Cookie: x", "/"),
])
def test_safe_next(raw, expected):
    assert safe_next(raw) == expected


def test_login_url_preserva_destino():
    assert login_url("/apps/erp/x?a=1") == "/login?next=%2Fapps%2Ferp%2Fx%3Fa%3D1"
    assert login_url("https://evil") == "/login"


# --- POST /auth/local (2.2) ---

def test_login_grava_cookie_httponly_e_devolve_next(client):
    auth.create_user("ed@t.local", "pw", "editor")
    r = client.post("/auth/local", json={"email": "ed@t.local", "password": "pw", "next": "/systems/1"})
    assert r.status_code == 200 and r.json() == {"ok": True, "next": "/systems/1"}
    set_cookie = r.headers["set-cookie"]
    assert set_cookie.startswith(f"{auth.COOKIE_NAME}=")
    assert "HttpOnly" in set_cookie and "SameSite=lax" in set_cookie
    token = r.cookies.get(auth.COOKIE_NAME)
    assert auth.resolve_principal(token).email == "ed@t.local"


def test_login_com_next_externo_volta_para_raiz(client):
    auth.create_user("ed@t.local", "pw", "editor")
    r = client.post("/auth/local", json={"email": "ed@t.local", "password": "pw", "next": "//evil.example"})
    assert r.json()["next"] == "/"


def test_login_invalido_e_generico(client):
    auth.create_user("ed@t.local", "pw", "editor")
    for email, pw in (("ed@t.local", "errada"), ("nao@existe", "pw")):
        r = client.post("/auth/local", json={"email": email, "password": pw})
        assert r.status_code == 401 and r.json() == {"ok": False, "error": "credenciais"}
        assert "set-cookie" not in r.headers


def test_logout_apaga_sessao_e_cookie(client):
    auth.create_user("ed@t.local", "pw", "editor")
    r = client.post("/auth/local", json={"email": "ed@t.local", "password": "pw"})
    token = r.cookies.get(auth.COOKIE_NAME)
    r = client.post("/auth/logout", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert f'{auth.COOKIE_NAME}=""' in r.headers["set-cookie"] or "Max-Age=0" in r.headers["set-cookie"]
    assert auth.resolve_principal(token) is None


# --- Conta em branco (change conta-em-branco-e-exclusao-de-usuario) ---

@pytest.mark.parametrize(("email", "password"), [("", ""), ("  ", "pw"), ("vazia@t.local", "")])
def test_login_em_branco_recusado_mesmo_com_conta_antiga(client, email, password):
    from appaiforge.db import session_scope
    from appaiforge.models import User
    from appaiforge.security import hash_password

    with session_scope() as s:
        s.add(User(email=email.strip(), password_hash=hash_password(password), type=UserType.admin))
    r = client.post("/auth/local", json={"email": email, "password": password})
    assert r.status_code == 401 and r.json()["error"] == "credenciais"
    assert auth.COOKIE_NAME not in r.cookies


def test_create_admin_recusa_campos_em_branco(clean_db, capsys):
    from appaiforge import cli
    from appaiforge.services import directory

    assert cli.main(["create-admin", "--email", " ", "--password", "pw"]) == 1
    assert cli.main(["create-admin", "--email", "adm@t.local", "--password", ""]) == 1
    assert "informe" in capsys.readouterr().err
    assert directory.list_users() == []


# --- Regravação do hash e inatividade (pentest A-21 e A-36) ---

def test_login_regrava_hash_de_custo_menor(clean_db, monkeypatch):
    from appaiforge import security
    from appaiforge.db import session_scope
    from appaiforge.models import User

    auth.create_user("velho@t.local", "pw-antiga", UserType.editor)
    with session_scope() as s:
        antes = s.query(User).filter_by(email="velho@t.local").one().password_hash
    monkeypatch.setattr(security, "_SCRYPT_N", 2**11)
    assert auth.authenticate("velho@t.local", "pw-antiga")
    with session_scope() as s:
        depois = s.query(User).filter_by(email="velho@t.local").one().password_hash
    assert antes.startswith("scrypt$1024$") and depois.startswith("scrypt$2048$")
    assert auth.authenticate("velho@t.local", "pw-antiga")  # a senha segue valendo
    with session_scope() as s:
        assert s.query(User).filter_by(email="velho@t.local").one().password_hash == depois


def test_senha_errada_nao_regrava_hash(clean_db, monkeypatch):
    from appaiforge import security
    from appaiforge.db import session_scope
    from appaiforge.models import User

    auth.create_user("velho@t.local", "pw-antiga", UserType.editor)
    monkeypatch.setattr(security, "_SCRYPT_N", 2**11)
    with pytest.raises(auth.LoginRejected):
        auth.authenticate("velho@t.local", "errada")
    with session_scope() as s:
        assert s.query(User).filter_by(email="velho@t.local").one().password_hash.startswith("scrypt$1024$")


def _set_last_used(token, when):
    from appaiforge.db import session_scope
    from appaiforge.models import Session as DbSession

    with session_scope() as s:
        s.get(DbSession, auth._token_fingerprint(token)).last_used_at = when


def test_sessao_parada_alem_do_limite_cai(clean_db):
    from appaiforge.models import utcnow

    user = auth.create_user("ana@t.local", "pw", UserType.editor)
    token = auth.create_session(user.id)
    _set_last_used(token, utcnow() - timedelta(hours=11))
    assert auth.resolve_principal(token) is not None
    _set_last_used(token, utcnow() - timedelta(hours=13))
    assert auth.resolve_principal(token) is None


def test_uso_renova_a_inatividade_sem_gravar_a_cada_pedido(clean_db):
    from appaiforge.db import session_scope
    from appaiforge.models import Session as DbSession
    from appaiforge.models import utcnow

    user = auth.create_user("ana@t.local", "pw", UserType.editor)
    token = auth.create_session(user.id)
    sid = auth._token_fingerprint(token)
    antigo = utcnow() - timedelta(hours=11)
    _set_last_used(token, antigo)
    assert auth.resolve_principal(token) is not None
    with session_scope() as s:
        renovado = s.get(DbSession, sid).last_used_at
    assert renovado > antigo + timedelta(hours=10)
    assert auth.resolve_principal(token) is not None
    with session_scope() as s:
        assert s.get(DbSession, sid).last_used_at == renovado  # dentro de 5 min não regrava


def test_identidade_guardada_na_tela_cai_com_a_inatividade(clean_db):
    from appaiforge.models import utcnow

    user = auth.create_user("ana@t.local", "pw", UserType.editor)
    token = auth.create_session(user.id)
    principal = auth.resolve_principal(token)
    assert auth.current_identity(principal) is not None
    _set_last_used(token, utcnow() - timedelta(hours=13))
    assert auth.current_identity(principal) is None


def test_inatividade_desligada_por_configuracao(clean_db, monkeypatch):
    from appaiforge.config import get_settings
    from appaiforge.models import utcnow

    monkeypatch.setattr(get_settings(), "session_idle_hours", 0)
    user = auth.create_user("ana@t.local", "pw", UserType.editor)
    token = auth.create_session(user.id)
    _set_last_used(token, utcnow() - timedelta(days=3))
    assert auth.resolve_principal(token) is not None


# --- Toda recusa de login custa o mesmo ---

def test_toda_recusa_de_login_faz_o_mesmo_trabalho(clean_db, monkeypatch):
    """E-mail inexistente, conta com hash antigo e conta com hash atual: sempre uma derivação no
    custo atual e uma no antigo. Sem isso, a resposta rápida revelava a conta de hash antigo."""
    from appaiforge import security

    monkeypatch.setattr(security, "_LEGACY_SCRYPT_N", 2**10)
    auth.create_user("antiga@t.local", "pw", UserType.editor)  # hash no custo "antigo" (2^10)
    monkeypatch.setattr(security, "_SCRYPT_N", 2**11)
    auth.create_user("nova@t.local", "pw", UserType.editor)  # hash no custo "atual" (2^11)
    monkeypatch.setattr(auth, "_DUMMY_HASH", None)
    monkeypatch.setattr(auth, "_LEGACY_DUMMY_HASH", None)
    auth._dummy_hash(), auth._legacy_dummy_hash()  # os hashes de descarte são criados uma vez só

    custos: list[int] = []
    real = security._scrypt
    monkeypatch.setattr(security, "_scrypt", lambda pw, salt, n, r, p, dklen: custos.append(n) or real(pw, salt, n, r, p, dklen))
    for email in ("ninguem@t.local", "antiga@t.local", "nova@t.local"):
        custos.clear()
        with pytest.raises(auth.LoginRejected):
            auth.authenticate(email, "senha-errada")
        assert sorted(custos) == [2**10, 2**11], email


def test_login_certo_nao_paga_o_trabalho_extra(clean_db, monkeypatch):
    from appaiforge import security

    auth.create_user("ana@t.local", "pw", UserType.editor)
    custos: list[int] = []
    real = security._scrypt
    monkeypatch.setattr(security, "_scrypt", lambda pw, salt, n, r, p, dklen: custos.append(n) or real(pw, salt, n, r, p, dklen))
    assert auth.authenticate("ana@t.local", "pw")
    assert custos == [security._SCRYPT_N]
