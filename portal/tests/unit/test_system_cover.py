"""Capa do sistema: validação, permissão, auditoria e rota da imagem
(change capa-e-acoes-no-card-de-sistema, tasks 2.1, 2.2 e 3.1)."""

from datetime import timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from appaiforge import auth
from appaiforge.cover_routes import router
from appaiforge.models import UserType
from appaiforge.services import audit, images
from appaiforge.services.systems import (
    COVER_MAX_BYTES,
    NotPermitted,
    create_system,
    get_system,
    get_system_cover,
    list_cover_versions,
    remove_system_cover,
    set_system_cover,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 32


@pytest.fixture()
def owner_system(clean_db):
    editor = auth.create_user("owner@cover.local", "pw", UserType.editor.value)
    return editor, create_system(editor, "Loja", "loja-cover")


def test_detecta_pelo_conteudo():
    assert images.detect_content_type(PNG) == "image/png"
    assert images.detect_content_type(JPEG) == "image/jpeg"
    assert images.detect_content_type(WEBP) == "image/webp"
    assert images.detect_content_type(b"<svg xmlns='http://www.w3.org/2000/svg'/>") is None
    assert images.detect_content_type(b"MZ\x90\x00 nao sou imagem") is None


def test_dono_envia_capa_valida_e_audita_sem_bytes(owner_system):
    editor, system = owner_system
    set_system_cover(system, PNG, editor)
    assert get_system_cover(system.id) == ("image/png", PNG)
    entries = [e for e in audit.list_by_system(system.id) if e["action"] == "system.cover.set"]
    assert entries and entries[0]["details"] == {"content_type": "image/png", "bytes": len(PNG)}


def test_novo_envio_substitui_a_capa(owner_system):
    editor, system = owner_system
    set_system_cover(system, PNG, editor)
    set_system_cover(system, JPEG, editor)
    assert get_system_cover(system.id) == ("image/jpeg", JPEG)


def test_arquivo_maior_que_2mb_e_recusado_e_mantem_a_capa(owner_system):
    editor, system = owner_system
    set_system_cover(system, PNG, editor)
    with pytest.raises(images.ImageTooLarge):
        set_system_cover(system, PNG + b"\x00" * COVER_MAX_BYTES, editor)
    assert get_system_cover(system.id) == ("image/png", PNG)


@pytest.mark.parametrize("conteudo", [b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"MZ\x90\x00 executavel"])
def test_formato_nao_aceito_e_recusado_mesmo_renomeado(owner_system, conteudo):
    editor, system = owner_system
    with pytest.raises(images.InvalidImage):
        set_system_cover(system, conteudo, editor)
    assert get_system_cover(system.id) is None


def test_remover_volta_ao_padrao_e_audita(owner_system):
    editor, system = owner_system
    set_system_cover(system, PNG, editor)
    remove_system_cover(system, editor)
    assert get_system_cover(system.id) is None
    assert any(e["action"] == "system.cover.remove" for e in audit.list_by_system(system.id))


def test_remover_sistema_sem_capa_nao_falha(owner_system):
    editor, system = owner_system
    remove_system_cover(system, editor)
    assert get_system_cover(system.id) is None


def test_quem_nao_gerencia_nao_altera(owner_system):
    editor, system = owner_system
    outro = auth.create_user("outro@cover.local", "pw", UserType.editor.value)
    with pytest.raises(NotPermitted):
        set_system_cover(system, PNG, outro)
    set_system_cover(system, PNG, editor)
    with pytest.raises(NotPermitted):
        remove_system_cover(system, outro)
    assert get_system_cover(system.id) is not None


def test_admin_altera_capa_de_outro(owner_system):
    _, system = owner_system
    admin = auth.create_user("adm@cover.local", "pw", UserType.admin.value)
    set_system_cover(system, WEBP, admin)
    assert get_system_cover(system.id) == ("image/webp", WEBP)


def test_versoes_so_dos_sistemas_com_capa(owner_system):
    editor, system = owner_system
    outro = create_system(editor, "Sem capa", "sem-capa")
    set_system_cover(system, PNG, editor)
    versoes = list_cover_versions([system.id, outro.id])
    assert set(versoes) == {system.id}
    assert list_cover_versions([]) == {}


# --- rota ---

@pytest.fixture()
def client(clean_db):
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _login(client: TestClient, email: str) -> None:
    token = auth.create_session(auth.create_user(email, "pw", UserType.app_user.value).id, ttl=timedelta(hours=1))
    client.cookies.set(auth.COOKIE_NAME, token)


def test_rota_sem_sessao_responde_401(client, owner_system):
    editor, system = owner_system
    set_system_cover(system, PNG, editor)
    assert client.get(f"/systems/{system.id}/cover").status_code == 401


def test_rota_entrega_a_imagem_a_quem_tem_acesso(client, owner_system):
    editor, system = owner_system
    set_system_cover(system, PNG, editor)
    client.cookies.set(auth.COOKIE_NAME, auth.create_session(editor.id, ttl=timedelta(hours=1)))
    r = client.get(f"/systems/{system.id}/cover")
    assert r.status_code == 200
    assert r.content == PNG
    assert r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "private" in r.headers["cache-control"]


def test_rota_sem_acesso_ao_sistema_responde_404(client, owner_system):
    editor, system = owner_system
    set_system_cover(system, PNG, editor)
    _login(client, "intruso@cover.local")
    assert client.get(f"/systems/{system.id}/cover").status_code == 404


def test_rota_sem_capa_responde_404(client, owner_system):
    editor, system = owner_system
    client.cookies.set(auth.COOKIE_NAME, auth.create_session(editor.id, ttl=timedelta(hours=1)))
    assert client.get(f"/systems/{system.id}/cover").status_code == 404


def test_rota_acesso_por_grupo(client, owner_system):
    editor, system = owner_system
    set_system_cover(system, PNG, editor)
    membro = auth.create_user("membro@cover.local", "pw", UserType.app_user.value)
    from appaiforge.db import session_scope
    from appaiforge.models import Group, GroupMember, SystemGroup

    with session_scope() as s:
        g = Group(name="vendas")
        s.add(g)
        s.flush()
        s.add_all([GroupMember(group_id=g.id, user_id=membro.id), SystemGroup(group_id=g.id, system_id=system.id)])
    client.cookies.set(auth.COOKIE_NAME, auth.create_session(membro.id, ttl=timedelta(hours=1)))
    assert client.get(f"/systems/{system.id}/cover").status_code == 200
