"""Chave própria de cada gateway de saída: derivação por sistema e versão, selo Fernet com validade
e troca da chave mestra (change `gateway-credencial-sob-demanda`)."""

import base64
import hashlib
import hmac
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.fernet import Fernet

from appaiforge import api_gateway_key as key
from appaiforge import auth, master_key
from appaiforge.config import get_settings
from appaiforge.db import session_scope
from appaiforge.models import System, UserType
from appaiforge.services.systems import create_system


@pytest.fixture()
def ctx(clean_db):
    owner = auth.create_user("dono@apigw.local", "pw", UserType.editor.value)
    x = create_system(owner, "Sistema X", "apigw-x")
    y = create_system(owner, "Sistema Y", "apigw-y")
    yield {"x": x, "y": y}
    get_settings.cache_clear()


def _version(system_id: str) -> int:
    with session_scope() as s:
        return s.get(System, system_id).api_gateway_key_version


def test_so_a_chave_do_proprio_sistema_abre(ctx):
    kx = key.rotate(ctx["x"].id)
    key.rotate(ctx["y"].id)
    body = key.seal(kx, {"nonce": "n"})
    assert key.open_request(ctx["x"].id, body) == ({"nonce": "n"}, kx)
    assert key.open_request(ctx["y"].id, body) is None
    assert key.open_request("inexistente", body) is None
    assert key.open_request(ctx["x"].id, b"lixo") is None


def test_chave_e_o_hmac_do_sistema_e_da_versao_com_a_chave_derivada(ctx):
    derived = master_key.derive_key(get_settings().secret_key, master_key.PURPOSE_API_GATEWAY)
    expected = base64.urlsafe_b64encode(hmac.new(derived, b"apigw:s1:3", hashlib.sha256).digest()).decode()
    assert key.emit("s1", 3) == expected


def test_chave_mestra_pura_nao_gera_chave_de_gateway():
    keyring = master_key.build_keyring("atual", "anterior", accept_legacy=True)
    assert master_key.api_gateway_keys(keyring) == tuple(
        master_key.derive_key(m, master_key.PURPOSE_API_GATEWAY) for m in ("atual", "anterior")
    )


def test_impressao_digital_nao_revela_a_chave():
    k = key.emit("s1", 1)
    assert key.fingerprint(k) == "v1-" + hashlib.sha256(k.encode()).hexdigest()[:16]


def test_sistema_novo_comeca_na_versao_zero(ctx):
    assert _version(ctx["x"].id) == 0


def test_girar_invalida_a_anterior(ctx):
    velha = key.rotate(ctx["x"].id)
    nova = key.rotate(ctx["x"].id)
    assert velha != nova
    assert _version(ctx["x"].id) == 2
    assert key.open_request(ctx["x"].id, key.seal(velha, {})) is None
    assert key.accepted_fingerprints(ctx["x"].id) == {key.fingerprint(nova)}


def test_giros_simultaneos_nao_repetem_chave(ctx):
    with ThreadPoolExecutor(max_workers=8) as pool:
        chaves = list(pool.map(key.rotate, [ctx["x"].id] * 16))
    assert len(set(chaves)) == 16
    assert _version(ctx["x"].id) == 16


def test_sistema_inexistente(clean_db):
    with pytest.raises(ValueError):
        key.rotate("inexistente")
    assert key.accepted_fingerprints("inexistente") == set()


def test_pedido_com_mais_de_60_segundos_e_recusado(ctx):
    k = key.rotate(ctx["x"].id)
    antigo = Fernet(k).encrypt_at_time(b"{}", int(time.time()) - 61)
    assert key.open_request(ctx["x"].id, antigo) is None


@pytest.mark.parametrize("conteudo", [b"[]", b'"texto"', b"1", b"null", b"nao e json", b"\xff\xfe"])
def test_conteudo_que_nao_e_objeto_json_e_recusado(ctx, conteudo):
    k = key.rotate(ctx["x"].id)
    assert key.open_request(ctx["x"].id, Fernet(k).encrypt(conteudo)) is None


def test_pedido_de_cerca_de_50_segundos_ainda_abre(ctx):
    k = key.rotate(ctx["x"].id)
    recente = Fernet(k).encrypt_at_time(b"{}", int(time.time()) - 50)
    assert key.open_request(ctx["x"].id, recente) == ({}, k)


def test_json_aninhado_demais_e_recusado(ctx):
    k = key.rotate(ctx["x"].id)
    fundo = Fernet(k).encrypt(b'{"a":' * 100_000)
    assert key.open_request(ctx["x"].id, fundo) is None


def test_troca_da_chave_mestra(ctx, keys):
    k = key.rotate(ctx["x"].id)
    antiga = get_settings().secret_key

    # com a anterior no chaveiro: o gateway que já existe continua aceito
    keys("nova-chave-mestra", antiga)
    assert key.open_request(ctx["x"].id, key.seal(k, {"a": 1})) == ({"a": 1}, k)
    atual = key.emit(ctx["x"].id, 1)
    assert atual != k
    assert key.accepted_fingerprints(ctx["x"].id) == {key.fingerprint(k), key.fingerprint(atual)}

    # sem a anterior: a chave antiga deixa de valer
    keys("nova-chave-mestra")
    assert key.open_request(ctx["x"].id, key.seal(k, {"a": 1})) is None
    assert key.fingerprint(k) not in key.accepted_fingerprints(ctx["x"].id)
