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
    assert len(chamadas) == 2 and all(h.startswith("scrypt$") for h in chamadas)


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
