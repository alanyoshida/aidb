"""Unitários de segurança: hash de senha, cifra e token HMAC (ADR 0006/0007)."""

import time

from appaiforge.security import (
    decrypt_secret,
    encrypt_secret,
    generate_secret,
    hash_password,
    sign_identity_token,
    verify_identity_token,
    verify_password,
)


def test_senha_nao_fica_em_texto_puro():
    stored = hash_password("minha-senha")
    assert "minha-senha" not in stored
    assert stored.startswith("scrypt$")


def test_verifica_senha_correta_e_recusa_errada():
    stored = hash_password("minha-senha")
    assert verify_password("minha-senha", stored)
    assert not verify_password("outra-senha", stored)
    assert not verify_password("minha-senha", "lixo")


def test_cifra_segredo_e_nao_o_expos():
    ciphertext = encrypt_secret("senha-do-banco")
    assert "senha-do-banco" not in ciphertext
    assert decrypt_secret(ciphertext) == "senha-do-banco"


def test_token_identidade_valido():
    secret = generate_secret()
    token = sign_identity_token(secret, {"user_id": "u1", "user_type": "app_user"}, ttl_seconds=60)
    payload = verify_identity_token(secret, token)
    assert payload is not None
    assert payload["user_id"] == "u1"


def test_token_identidade_rejeita_assinatura_falsificada():
    secret = generate_secret()
    token = sign_identity_token(secret, {"user_id": "u1"}, ttl_seconds=60)
    assert verify_identity_token(generate_secret(), token) is None
    assert verify_identity_token(secret, token + "x") is None


def test_token_identidade_rejeita_expirado():
    secret = generate_secret()
    token = sign_identity_token(secret, {"user_id": "u1"}, ttl_seconds=-1)
    assert verify_identity_token(secret, token) is None
    assert time.time() > 0


# --- Custo do scrypt (pentest A-21) ---

def test_custo_de_producao_do_scrypt():
    from appaiforge import security

    assert security.PRODUCTION_SCRYPT_N == 2**17


def test_hash_no_custo_de_producao_confere(monkeypatch):
    from appaiforge import security

    monkeypatch.setattr(security, "_SCRYPT_N", security.PRODUCTION_SCRYPT_N)
    stored = security.hash_password("s3nha")
    assert stored.startswith("scrypt$131072$8$1$")
    assert security.verify_password("s3nha", stored) and not security.verify_password("outra", stored)
    assert not security.password_needs_rehash(stored)


def test_hash_de_custo_menor_vale_e_pede_regravacao(monkeypatch):
    from appaiforge import security

    antigo = security.hash_password("s3nha")  # custo baixo dos testes
    monkeypatch.setattr(security, "_SCRYPT_N", 2**12)
    assert security.verify_password("s3nha", antigo)
    assert security.password_needs_rehash(antigo)
    assert security.password_needs_rehash("lixo")


def test_parametros_absurdos_no_hash_sao_recusados_sem_derivar():
    from appaiforge import security

    assert not security.verify_password("x", "scrypt$1073741824$8$1$AAAA$AAAA")
