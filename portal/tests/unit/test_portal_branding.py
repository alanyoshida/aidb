"""Marca do portal: padrão, nome, logo, permissão, auditoria e rota pública
(change logo-e-nome-do-portal, tasks 1.1, 2.1 e 3.1)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from appaiforge import auth
from appaiforge.branding_routes import router
from appaiforge.db import session_scope
from appaiforge.models import ManagementAudit, PortalBranding, UserType
from appaiforge.services import branding, images
from appaiforge.services.systems import NotPermitted

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


@pytest.fixture()
def admin(clean_db):
    return auth.create_user("adm@marca.local", "pw", UserType.admin.value)


@pytest.fixture()
def editor(clean_db):
    return auth.create_user("ed@marca.local", "pw", UserType.editor.value)


def _audit_actions() -> list[str]:
    with session_scope() as s:
        return [a for a in s.execute(select(ManagementAudit.action).order_by(ManagementAudit.created_at)).scalars()]


def test_sem_configuracao_vale_o_padrao(clean_db):
    b = branding.get_branding()
    assert (b.name, b.logo_version) == ("AIDB", None)
    assert branding.get_logo() is None


def test_admin_troca_o_nome_e_audita(admin):
    branding.set_brand_name("  Minha Empresa  ", admin)
    assert branding.get_branding().name == "Minha Empresa"
    assert "portal.branding.name" in _audit_actions()


@pytest.mark.parametrize("nome", ["", "   ", "x" * 41])
def test_nome_vazio_ou_longo_e_recusado_e_mantem_o_anterior(admin, nome):
    branding.set_brand_name("Marca", admin)
    with pytest.raises(branding.InvalidBrandName):
        branding.set_brand_name(nome, admin)
    assert branding.get_branding().name == "Marca"


def test_admin_envia_logo_valido_e_audita_sem_bytes(admin):
    branding.set_logo(PNG, admin)
    assert branding.get_logo() == ("image/png", PNG)
    assert branding.get_branding().logo_version is not None
    with session_scope() as s:
        entry = s.execute(select(ManagementAudit).where(ManagementAudit.action == "portal.branding.logo.set")).scalar_one()
        assert entry.details == {"content_type": "image/png", "bytes": len(PNG)}


def test_novo_envio_substitui_o_logo(admin):
    branding.set_logo(PNG, admin)
    branding.set_logo(JPEG, admin)
    assert branding.get_logo() == ("image/jpeg", JPEG)


def test_logo_maior_que_1mb_e_recusado(admin):
    branding.set_logo(PNG, admin)
    with pytest.raises(images.ImageTooLarge):
        branding.set_logo(PNG + b"\x00" * branding.LOGO_MAX_BYTES, admin)
    assert branding.get_logo() == ("image/png", PNG)


@pytest.mark.parametrize("conteudo", [b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"MZ\x90\x00 executavel"])
def test_svg_ou_arquivo_renomeado_e_recusado(admin, conteudo):
    with pytest.raises(images.InvalidImage):
        branding.set_logo(conteudo, admin)
    assert branding.get_logo() is None


def test_remover_logo_volta_ao_texto_e_mantem_o_nome(admin):
    branding.set_brand_name("Marca", admin)
    branding.set_logo(PNG, admin)
    branding.remove_logo(admin)
    b = branding.get_branding()
    assert (b.name, b.logo_version) == ("Marca", None)
    assert "portal.branding.logo.remove" in _audit_actions()


def test_remover_sem_configuracao_nao_falha(admin):
    branding.remove_logo(admin)
    assert branding.get_branding().logo_version is None


def test_quem_nao_e_admin_nao_altera(admin, editor):
    branding.set_logo(PNG, admin)
    for acao in (
        lambda: branding.set_brand_name("Invasor", editor),
        lambda: branding.set_logo(JPEG, editor),
        lambda: branding.remove_logo(editor),
    ):
        with pytest.raises(NotPermitted):
            acao()
    assert branding.get_branding().name == "AIDB"
    assert branding.get_logo() == ("image/png", PNG)


def test_leitura_da_marca_nao_carrega_os_bytes(admin):
    branding.set_logo(PNG, admin)
    with session_scope() as s:
        row = s.execute(select(PortalBranding)).scalar_one()
        assert "logo_data" not in row.__dict__


# --- rota pública ---

@pytest.fixture()
def client(clean_db):
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def test_rota_entrega_o_logo_sem_sessao(client, admin):
    branding.set_logo(PNG, admin)
    r = client.get("/branding/logo")
    assert r.status_code == 200
    assert r.content == PNG
    assert r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "public" in r.headers["cache-control"]


def test_rota_sem_logo_responde_404(client):
    assert client.get("/branding/logo").status_code == 404
