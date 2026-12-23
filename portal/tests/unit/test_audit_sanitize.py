"""Auditoria: segredo é barrado pelo nome da chave e também pelo valor."""

import pytest

from appaiforge.services.audit import _sanitize


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        ("postgresql://app:s3nh4@db:5432/x", "postgresql://app:[removido]@db:5432/x"),
        ("falhou em mysql://root:p@ss/w#rd@db/x agora", "falhou em mysql://root:[removido]@db/x agora"),
        ("Authorization: Bearer abcdef0123456789", "Authorization: Bearer [removido]"),
        ("usa " + "ghp" + "_" + "a1B2" * 9, "usa [removido]"),
        ("-----BEGIN " + "RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----", "[removido]"),
    ],
)
def test_valor_com_cara_de_segredo_e_mascarado(valor, esperado):
    assert _sanitize({"erro": valor}) == {"erro": esperado}
    assert _sanitize({"itens": [{"erro": valor}]}) == {"itens": [{"erro": esperado}]}


def test_chave_sensivel_aninhada_e_descartada():
    assert _sanitize({"antes": {"host": "db", "password": "x"}, "token": "y"}) == {"antes": {"host": "db"}}


@pytest.mark.parametrize(
    "valor",
    ["https://git.exemplo.com:8443/grupo/repo.git", "git@git.exemplo.com:grupo/repo.git", "dono@exemplo.com",
     "3837515ab0f3c1d2e4f5a6b7c8d9e0f1a2b3c4d5", "sha256:" + "ab" * 32, 42, True, None],
)
def test_valor_comum_fica_como_esta(valor):
    assert _sanitize({"alvo": valor}) == {"alvo": valor}
