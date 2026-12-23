"""Chaveiro da chave mestra: derivação por uso, leitura do esquema antigo e rotação
(change `chaveiro-da-chave-mestra`)."""

import base64
import hashlib
import hmac

import pytest
from cryptography.fernet import Fernet, InvalidToken

from appaiforge import inference_token, master_key
from appaiforge.security import decrypt_secret, encrypt_secret, reencrypt_secret


def _legacy_encrypt(master: str, plaintext: str) -> str:
    """Como o portal cifrava antes desta change: Fernet com SHA-256(chave mestra)."""
    key = base64.urlsafe_b64encode(hashlib.sha256(master.encode()).digest())
    return Fernet(key).encrypt(plaintext.encode()).decode()


def _legacy_inference_token(master: str, system_id: str, version: int) -> str:
    """Como o portal assinava antes desta change: HMAC com a própria chave mestra."""
    message = f"inference:{system_id}:{version}".encode()
    return f"{system_id}.{hmac.new(master.encode(), message, hashlib.sha256).hexdigest()}"


# --- derivação e separação entre os usos ---


def test_cada_uso_tem_chave_propria():
    secrets_key = master_key.derive_key("mestra", master_key.PURPOSE_SECRETS)
    inference_key = master_key.derive_key("mestra", master_key.PURPOSE_INFERENCE_TOKEN)
    assert len(secrets_key) == len(inference_key) == 32
    assert secrets_key != inference_key


def test_chave_derivada_nao_e_a_mestra_nem_a_do_esquema_antigo():
    for purpose in master_key.PURPOSES:
        derived = master_key.derive_key("mestra", purpose)
        assert derived != b"mestra"
        assert derived != hashlib.sha256(b"mestra").digest()


def test_derivacao_e_estavel_e_depende_da_chave_mestra():
    assert master_key.derive_key("a", master_key.PURPOSE_SECRETS) == master_key.derive_key("a", master_key.PURPOSE_SECRETS)
    assert master_key.derive_key("a", master_key.PURPOSE_SECRETS) != master_key.derive_key("b", master_key.PURPOSE_SECRETS)


def test_uso_desconhecido_e_recusado():
    with pytest.raises(ValueError):
        master_key.derive_key("mestra", "outro-uso")


def test_chave_do_token_de_inferencia_nao_decifra_segredo(keys):
    keys("mestra")
    ciphertext = encrypt_secret("senha-do-banco")
    inference_key = master_key.derive_key("mestra", master_key.PURPOSE_INFERENCE_TOKEN)
    with pytest.raises(InvalidToken):
        Fernet(base64.urlsafe_b64encode(inference_key)).decrypt(ciphertext.encode())


def test_chave_da_cifra_nao_assina_token_de_inferencia(keys):
    keys("mestra")
    secrets_key = master_key.derive_key("mestra", master_key.PURPOSE_SECRETS)
    forged = "sys1." + hmac.new(secrets_key, b"inference:sys1:0", hashlib.sha256).hexdigest()
    assert inference_token.validate(forged, 0) is None


def test_chaves_anteriores_ignora_vazios_espacos_e_repeticao():
    assert master_key.parse_previous(" b , ,c,") == ("b", "c")
    assert master_key.build_keyring("a", "b, a, b").masters == ("a", "b")


# --- cifra de segredos: esquema antigo ---


def test_segredo_do_esquema_antigo_continua_legivel_sem_configurar_nada(keys):
    keys("mestra")
    assert decrypt_secret(_legacy_encrypt("mestra", "senha-do-banco")) == "senha-do-banco"


def test_segredo_novo_nao_usa_o_esquema_antigo(keys):
    keys("mestra")
    ciphertext = encrypt_secret("senha-do-banco")
    legacy = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"mestra").digest()))
    with pytest.raises(InvalidToken):
        legacy.decrypt(ciphertext.encode())
    assert decrypt_secret(ciphertext) == "senha-do-banco"


def test_recifrar_tira_o_segredo_do_esquema_antigo(keys):
    keys("mestra")
    renewed = reencrypt_secret(_legacy_encrypt("mestra", "senha-do-banco"))
    assert renewed is not None
    keys("mestra", accept_legacy=False)
    assert decrypt_secret(renewed) == "senha-do-banco"


def test_esquema_antigo_recusado_quando_desligado(keys):
    keys("mestra", accept_legacy=False)
    with pytest.raises(InvalidToken):
        decrypt_secret(_legacy_encrypt("mestra", "senha-do-banco"))


# --- cifra de segredos: rotação ---


def test_troca_de_chave_sem_a_anterior_deixa_o_segredo_ilegivel(keys):
    keys("chave-a")
    ciphertext = encrypt_secret("senha-do-banco")
    keys("chave-b")
    with pytest.raises(InvalidToken):
        decrypt_secret(ciphertext)


def test_rotacao_le_com_a_anterior_e_cifra_com_a_atual(keys):
    keys("chave-a")
    old = encrypt_secret("senha-do-banco")
    keys("chave-b", previous="chave-a")
    assert decrypt_secret(old) == "senha-do-banco"
    new = encrypt_secret("outra-senha")
    keys("chave-b")  # sem a anterior: só o que foi cifrado depois da troca
    assert decrypt_secret(new) == "outra-senha"


def test_rotacao_completa_recifra_e_dispensa_a_chave_anterior(keys):
    keys("chave-a")
    old = encrypt_secret("senha-do-banco")
    keys("chave-b", previous="chave-a")
    renewed = reencrypt_secret(old)
    assert renewed is not None and renewed != old
    keys("chave-b", accept_legacy=False)
    assert decrypt_secret(renewed) == "senha-do-banco"


def test_rotacao_tambem_le_o_esquema_antigo_da_chave_anterior(keys):
    old = _legacy_encrypt("chave-a", "senha-do-banco")
    keys("chave-b", previous="chave-a")
    assert decrypt_secret(old) == "senha-do-banco"


def test_recifrar_nao_toca_o_que_ja_esta_na_chave_atual(keys):
    keys("chave-b", previous="chave-a")
    assert reencrypt_secret(encrypt_secret("senha-do-banco")) is None


def test_recifrar_valor_que_nenhuma_chave_decifra_falha(keys):
    keys("chave-a")
    ciphertext = encrypt_secret("senha-do-banco")
    keys("chave-c", previous="chave-b")
    with pytest.raises(InvalidToken):
        reencrypt_secret(ciphertext)


# --- token de inferência ---


def test_token_de_inferencia_novo_nao_e_assinado_com_a_chave_mestra(keys):
    keys("mestra")
    assert inference_token.emit("sys1", 0) != _legacy_inference_token("mestra", "sys1", 0)
    assert inference_token.validate(inference_token.emit("sys1", 0), 0) == "sys1"


def test_token_de_inferencia_do_esquema_antigo_continua_valendo(keys):
    keys("mestra")
    assert inference_token.validate(_legacy_inference_token("mestra", "sys1", 3), 3) == "sys1"
    assert inference_token.validate(_legacy_inference_token("mestra", "sys1", 2), 3) is None  # revogado


def test_token_de_inferencia_do_esquema_antigo_recusado_quando_desligado(keys):
    keys("mestra", accept_legacy=False)
    assert inference_token.validate(_legacy_inference_token("mestra", "sys1", 0), 0) is None


def test_token_de_inferencia_vale_durante_a_rotacao_e_cai_sem_a_chave_anterior(keys):
    keys("chave-a")
    token = inference_token.emit("sys1", 0)
    keys("chave-b", previous="chave-a")
    assert inference_token.validate(token, 0) == "sys1"
    assert inference_token.emit("sys1", 0) != token  # o novo nasce com a chave atual
    keys("chave-b")
    assert inference_token.validate(token, 0) is None


def test_token_de_inferencia_de_outra_chave_mestra_e_recusado(keys):
    keys("chave-a")
    token = inference_token.emit("sys1", 0)
    keys("chave-b", previous="chave-c")
    assert inference_token.validate(token, 0) is None
