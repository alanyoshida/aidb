"""`appaiforge reencrypt-secrets`: recifra o banco com a chave atual
(change `chaveiro-da-chave-mestra`)."""

import base64
import hashlib

from cryptography.fernet import Fernet
from sqlalchemy import select

from appaiforge import cli
from appaiforge.db import session_scope
from appaiforge.models import Base, ProviderKey
from appaiforge.security import decrypt_secret, encrypt_secret
from appaiforge.services.secret_rekey import ENCRYPTED_COLUMNS, reencrypt_all


def _legacy_encrypt(master: str, plaintext: str) -> str:
    key = base64.urlsafe_b64encode(hashlib.sha256(master.encode()).digest())
    return Fernet(key).encrypt(plaintext.encode()).decode()


def _store(provider: str, ciphertext: str) -> None:
    with session_scope() as s:
        s.add(ProviderKey(provider=provider, key_encrypted=ciphertext))


def _stored(provider: str) -> str:
    with session_scope() as s:
        return s.execute(select(ProviderKey.key_encrypted).where(ProviderKey.provider == provider)).scalar_one()


def _provider_keys(report):
    return next(c for c in report.columns if (c.table, c.column) == ("provider_keys", "key_encrypted"))


def test_lista_cobre_toda_coluna_cifrada_dos_modelos():
    in_models = {
        (table.name, column.name)
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if column.name.endswith(("_encrypted", "_enc"))
    }
    listed = {(model.__tablename__, column) for model, column in ENCRYPTED_COLUMNS}
    assert listed == in_models


def test_recifra_esquema_antigo_e_chave_anterior_e_dispensa_ambos(clean_db, keys):
    keys("chave-a")
    _store("anthropic", encrypt_secret("sk-da-chave-anterior"))
    _store("openai", _legacy_encrypt("chave-a", "sk-do-esquema-antigo"))
    keys("chave-b", previous="chave-a")
    _store("glm", encrypt_secret("sk-ja-atual"))
    current_before = _stored("glm")

    report = reencrypt_all()

    col = _provider_keys(report)
    assert (col.reencrypted, col.current, col.failed) == (2, 1, [])
    assert _stored("glm") == current_before
    keys("chave-b", accept_legacy=False)  # sem a chave anterior e sem o esquema antigo
    assert decrypt_secret(_stored("anthropic")) == "sk-da-chave-anterior"
    assert decrypt_secret(_stored("openai")) == "sk-do-esquema-antigo"
    assert decrypt_secret(_stored("glm")) == "sk-ja-atual"


def test_rodar_de_novo_nao_muda_nada(clean_db, keys):
    keys("chave-a")
    _store("anthropic", encrypt_secret("sk-1"))
    keys("chave-b", previous="chave-a")
    reencrypt_all()
    after_first = _stored("anthropic")

    report = reencrypt_all()

    assert report.reencrypted == 0
    assert _stored("anthropic") == after_first


def test_simulacao_conta_e_nao_grava(clean_db, keys):
    keys("chave-a")
    _store("anthropic", encrypt_secret("sk-1"))
    before = _stored("anthropic")
    keys("chave-b", previous="chave-a")

    report = reencrypt_all(dry_run=True)

    assert report.reencrypted == 1
    assert _stored("anthropic") == before


def test_valor_ilegivel_fica_como_esta_e_o_comando_falha(clean_db, keys, capsys):
    keys("chave-a")
    _store("anthropic", encrypt_secret("sk-perdida"))
    unreadable = _stored("anthropic")
    keys("chave-c", previous="chave-b")
    _store("openai", _legacy_encrypt("chave-b", "sk-legivel"))

    code = cli.main(["reencrypt-secrets"])

    out = capsys.readouterr()
    assert code == 1
    assert "provider_keys.key_encrypted" in out.err
    assert "sk-perdida" not in out.out + out.err
    assert _stored("anthropic") == unreadable
    keys("chave-c", accept_legacy=False)
    assert decrypt_secret(_stored("openai")) == "sk-legivel"  # o legível foi recifrado mesmo assim


def test_comando_informa_o_que_recifrou(clean_db, keys, capsys):
    keys("chave-a")
    _store("anthropic", encrypt_secret("sk-1"))
    keys("chave-b", previous="chave-a")

    assert cli.main(["reencrypt-secrets", "--dry-run"]) == 0
    assert "1 valor(es) seriam recifrados" in capsys.readouterr().out
    assert cli.main(["reencrypt-secrets"]) == 0
    assert "provider_keys.key_encrypted: 1 recifrados" in capsys.readouterr().out
