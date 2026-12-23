"""Endurecimento do portal a partir do pentest da 1.18.0: segredos de exemplo em produção,
cookie de sessão, cabeçalhos de segurança, documentação da API e tempo do login."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from appaiforge import auth, http_hardening, installation
from appaiforge.config import get_settings


@pytest.fixture()
def settings_env(monkeypatch):
    def _set(**env):
        for key, value in env.items():
            monkeypatch.setenv(f"APPAIFORGE_{key}", value)
        get_settings.cache_clear()

    yield _set
    monkeypatch.undo()
    get_settings.cache_clear()


# --- segredos de exemplo ---

@pytest.mark.parametrize("env, citado", [
    ({"SECRET_KEY": "dev-only-change-me"}, "APPAIFORGE_SECRET_KEY"),
    ({"SECRET_KEY": "change-me-in-production"}, "APPAIFORGE_SECRET_KEY"),
    ({"SECRET_KEY": " "}, "APPAIFORGE_SECRET_KEY"),
    ({"DB_GATE_PROXY_SERVICE_TOKEN": "troque-este-token"}, "APPAIFORGE_DB_GATE_PROXY_SERVICE_TOKEN"),
    ({"INFERENCE_BROKER_SERVICE_TOKEN": "troque-este-token"}, "APPAIFORGE_INFERENCE_BROKER_SERVICE_TOKEN"),
    ({"API_GATEWAY_SERVICE_TOKEN": "troque-este-token"}, "APPAIFORGE_API_GATEWAY_SERVICE_TOKEN"),
])
def test_producao_recusa_segredo_de_exemplo(settings_env, env, citado):
    settings_env(INSTALLATION_ROLE="production", PUBLIC_BASE_URL="https://aidb.exemplo.com",
                 **{"SECRET_KEY": "x" * 64, **env})
    with pytest.raises(installation.DefaultSecretInProduction, match=citado):
        installation.check_production_secrets()


def test_producao_com_segredos_proprios_sobe(settings_env):
    settings_env(INSTALLATION_ROLE="production", SECRET_KEY="a" * 64, PUBLIC_BASE_URL="https://aidb.exemplo.com",
                 DB_GATE_PROXY_SERVICE_TOKEN="b" * 64, API_GATEWAY_SERVICE_TOKEN="")
    installation.check_production_secrets()


def test_desenvolvimento_aceita_os_valores_de_exemplo(settings_env):
    settings_env(INSTALLATION_ROLE="development", SECRET_KEY="change-me-in-production",
                 DB_GATE_PROXY_SERVICE_TOKEN="troque-este-token")
    installation.check_production_secrets()


# --- produção sem TLS não sobe ---

@pytest.mark.parametrize("url", ["http://aidb.pilot.test", "", "aidb.exemplo.com"])
def test_producao_sem_https_nao_sobe(settings_env, url):
    settings_env(INSTALLATION_ROLE="production", SECRET_KEY="a" * 64, PUBLIC_BASE_URL=url)
    with pytest.raises(installation.InsecureProductionUrl, match="https://"):
        installation.check_production_secrets()


def test_producao_sem_https_liberada_explicitamente_avisa(settings_env, caplog):
    settings_env(INSTALLATION_ROLE="production", SECRET_KEY="a" * 64, PUBLIC_BASE_URL="http://portal-prod:8080",
                 ALLOW_INSECURE_PUBLIC_URL="true")
    with caplog.at_level("WARNING"):
        installation.check_production_secrets()
    assert "sem `Secure`" in caplog.text


def test_producao_com_https_sobe(settings_env):
    settings_env(INSTALLATION_ROLE="production", SECRET_KEY="a" * 64, PUBLIC_BASE_URL="https://aidb.exemplo.com")
    installation.check_production_secrets()


def test_desenvolvimento_sem_https_sobe(settings_env):
    settings_env(INSTALLATION_ROLE="development", PUBLIC_BASE_URL="http://localhost:8080")
    installation.check_production_secrets()


# --- cabeçalhos de segurança e documentação da API ---

def _client() -> TestClient:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.middleware("http")(http_hardening.security_headers)

    @app.get("/ping")
    def ping():
        return {"ok": True}

    return TestClient(app)


def test_cabecalhos_de_seguranca_em_toda_resposta(settings_env):
    settings_env(PUBLIC_BASE_URL="http://localhost:8080")
    headers = _client().get("/ping").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "SAMEORIGIN"
    assert headers["referrer-policy"] == "same-origin"
    policy = dict(d.split(" ", 1) for d in headers["content-security-policy"].split("; "))
    assert policy["default-src"] == "'self'" and policy["object-src"] == "'none'"
    assert not any("http" in sources or "*" in sources for sources in policy.values())
    assert "strict-transport-security" not in headers


def test_hsts_so_com_endereco_https(settings_env):
    settings_env(PUBLIC_BASE_URL="https://aidb.exemplo.com")
    assert "max-age=31536000" in _client().get("/ping").headers["strict-transport-security"]


def test_portal_nao_publica_a_documentacao_da_api():
    from pathlib import Path

    text = (Path(auth.__file__).parent / "main.py").read_text()
    assert "docs_url=None" in text and "redoc_url=None" in text and "openapi_url=None" in text


# --- login: o hash é calculado mesmo sem conta ---

def test_login_calcula_o_hash_para_conta_inexistente(clean_db, monkeypatch):
    auth.create_user("existe@t.local", "pw", "editor")
    chamadas = []
    real = auth.verify_password
    monkeypatch.setattr(auth, "verify_password", lambda p, h: chamadas.append(h) or real(p, h))

    for email in ("existe@t.local", "nao-existe@t.local"):
        with pytest.raises(auth.LoginRejected):
            auth.authenticate(email, "senha-errada")
    # duas conferências por recusa: a da conta (ou do descarte) e a que iguala o trabalho
    assert len(chamadas) == 4 and all(h.startswith("scrypt$") for h in chamadas)


def test_hash_de_descarte_nunca_autentica(clean_db):
    with pytest.raises(auth.LoginRejected):
        auth.authenticate("nao-existe@t.local", "")
    with pytest.raises(auth.LoginRejected):
        auth.authenticate("", "qualquer")


# --- admin de demonstração sem senha fixa (pentest A-09) ---

def _demo_admin():
    from sqlalchemy import select

    from appaiforge.db import session_scope
    from appaiforge.models import User
    from appaiforge.services.directory import DEMO_ADMIN_EMAIL

    with session_scope() as s:
        user = s.execute(select(User).where(User.email == DEMO_ADMIN_EMAIL)).scalar_one()
        return user.password_hash


def test_admin_de_demonstracao_nasce_com_senha_aleatoria_no_log(clean_db, monkeypatch, caplog):
    import re

    from appaiforge.security import verify_password
    from appaiforge.services.directory import seed_demo_admin

    monkeypatch.setenv("APPAIFORGE_SEED_DEMO_ADMIN", "1")
    monkeypatch.delenv("APPAIFORGE_DEMO_ADMIN_PASSWORD", raising=False)
    with caplog.at_level("WARNING"):
        seed_demo_admin()
    stored = _demo_admin()
    assert not verify_password("admin123", stored)
    logged = re.search(r"senha (\S+)\.", caplog.text).group(1)
    assert verify_password(logged, stored)


def test_admin_de_demonstracao_usa_a_senha_informada_sem_logar(clean_db, monkeypatch, caplog):
    from appaiforge.security import verify_password
    from appaiforge.services.directory import seed_demo_admin

    monkeypatch.setenv("APPAIFORGE_SEED_DEMO_ADMIN", "1")
    monkeypatch.setenv("APPAIFORGE_DEMO_ADMIN_PASSWORD", "senha-do-compose")
    with caplog.at_level("WARNING"):
        seed_demo_admin()
    assert verify_password("senha-do-compose", _demo_admin())
    assert "senha-do-compose" not in caplog.text


# --- endpoints internos fora da borda (pentest A-29) e logout só por POST (A-24) ---

def _internal_client() -> TestClient:
    app = FastAPI()
    app.middleware("http")(http_hardening.security_headers)

    @app.post("/internal/db-gate/audit")
    def audit():
        return {"ok": True}

    @app.get("/internal/edge/auth/erp")
    def edge_auth():
        return {"ok": True}

    return TestClient(app)


def test_endpoint_interno_some_quando_vem_pela_borda():
    client = _internal_client()
    assert client.post("/internal/db-gate/audit").status_code == 200  # sidecar, direto no portal
    assert client.post("/internal/db-gate/audit", headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 404


def test_forward_auth_continua_atendendo_o_traefik():
    client = _internal_client()
    assert client.get("/internal/edge/auth/erp", headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 200


def test_logout_nao_aceita_get():
    from appaiforge.auth_routes import router

    app = FastAPI()
    app.include_router(router)
    assert TestClient(app).get("/auth/logout", follow_redirects=False).status_code == 405


# --- serviços admin conferem a permissão vigente (pentest A-25) ---

def test_admin_rebaixado_com_a_tela_aberta_nao_cria_usuario(clean_db):
    from appaiforge import auth
    from appaiforge.db import session_scope
    from appaiforge.models import User, UserType
    from appaiforge.services import directory

    admin = auth.create_user("chefe@t.local", "pw", UserType.admin.value)
    directory.create_user_as_admin("a@t.local", "pw", UserType.editor.value, actor=admin)
    with session_scope() as s:
        s.get(User, admin.id).type = UserType.editor
    with pytest.raises(PermissionError):
        directory.create_user_as_admin("b@t.local", "pw", UserType.editor.value, actor=admin)  # objeto antigo


def test_admin_desativado_com_a_tela_aberta_nao_age(clean_db):
    from appaiforge import auth
    from appaiforge.db import session_scope
    from appaiforge.models import User, UserType
    from appaiforge.services import directory

    admin = auth.create_user("chefe2@t.local", "pw", UserType.admin.value)
    with session_scope() as s:
        s.get(User, admin.id).active = False
    with pytest.raises(PermissionError):
        directory.create_group("financeiro", actor=admin)


def test_token_do_broker_vale_so_no_cabecalho():
    """Pentest A-29: na query string o token ia para logs de acesso."""
    from starlette.requests import Request

    from appaiforge.http_hardening import broker_token

    def request(headers=(), query=b""):
        return Request({"type": "http", "method": "POST", "path": "/internal/inference/usage",
                        "headers": list(headers), "query_string": query})

    assert broker_token(request(query=b"token=segredo")) == ""
    assert broker_token(request(headers=[(b"x-aidb-broker-token", b"segredo")])) == "segredo"


# --- atributos da interface com texto variável (pentest A-23) ---

def test_testid_guarda_o_texto_inteiro_como_valor():
    from nicegui import Client, ui
    from nicegui.page import page

    from appaiforge.ui.common import testid

    hostile = 'user-card:a@b.c" href=javascript:alert(1) x="'
    # com cliente próprio: sem ele, o elemento dependia do contexto deixado por outro teste do
    # mesmo processo, e o resultado mudava com a ordem da rodada
    with Client(page("/testid")).content:
        element = testid(ui.element("div"), hostile)
    assert dict(element.props) == {"data-testid": hostile}


def test_nenhuma_tela_monta_testid_de_dado_por_fstring():
    import pathlib
    import re

    ui_dir = pathlib.Path(__file__).resolve().parents[2] / "appaiforge" / "ui"
    risky = re.compile(r"""props\(f["']data-testid=[\w-]*:?\{(email|name|provider|c\[|item\[|g\[|version\[)""")
    offenders = [f"{p.name}:{i}" for p in ui_dir.glob("*.py")
                 for i, line in enumerate(p.read_text().splitlines(), 1) if risky.search(line)]
    assert offenders == []
