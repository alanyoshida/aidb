"""Recifra com a chave atual tudo o que o portal guarda cifrado (change `chaveiro-da-chave-mestra`).

É o passo que fecha uma troca de `APPAIFORGE_SECRET_KEY` e a saída do esquema antigo de cifra:
depois dele nenhum valor do banco depende de uma chave anterior. Idempotente — um valor que já
está na chave atual não é tocado — e nunca apaga nem sobrescreve o que não conseguiu decifrar.
"""

from dataclasses import dataclass, field

from cryptography.fernet import InvalidToken
from sqlalchemy import inspect, select

from ..db import session_scope
from ..models import (
    DbConnection, DeploySettings, ExternalSecret, ProviderKey, Session, System, SystemGitRemote,
)
from ..security import reencrypt_secret

# Toda coluna cifrada com `security.encrypt_secret`. Um teste confere esta lista contra os modelos:
# coluna cifrada nova que ficar de fora quebra o teste, em vez de ficar para trás numa rotação.
ENCRYPTED_COLUMNS: tuple[tuple[type, str], ...] = (
    (Session, "refresh_token_enc"),
    (Session, "id_token_enc"),
    (ExternalSecret, "value_encrypted"),
    (DbConnection, "password_encrypted"),
    (SystemGitRemote, "private_key_encrypted"),
    (SystemGitRemote, "api_token_encrypted"),
    (DeploySettings, "webhook_secret_encrypted"),
    (ProviderKey, "key_encrypted"),
    (System, "harness_token_encrypted"),
)


@dataclass
class ColumnReport:
    table: str
    column: str
    current: int = 0        # já estavam na chave atual
    reencrypted: int = 0    # recifrados (ou a recifrar, em simulação)
    failed: list[str] = field(default_factory=list)  # identificadores que nenhuma chave decifra


@dataclass
class RekeyReport:
    dry_run: bool
    columns: list[ColumnReport] = field(default_factory=list)

    @property
    def reencrypted(self) -> int:
        return sum(c.reencrypted for c in self.columns)

    @property
    def failed(self) -> int:
        return sum(len(c.failed) for c in self.columns)


def _row_id(row) -> str:
    """Começo do identificador da linha: basta para achá-la e não expõe o identificador inteiro
    (o de `sessions` é a própria credencial da sessão)."""
    return ",".join(str(part)[:8] for part in inspect(row).identity) + "…"


def reencrypt_all(dry_run: bool = False) -> RekeyReport:
    """Passa por todas as colunas cifradas e regrava com a chave atual o que não está nela.

    Com `dry_run`, só conta. Um valor que nenhuma chave do chaveiro decifra fica como está e
    entra em `failed` com tabela, coluna e identificador da linha — nunca o valor."""
    report = RekeyReport(dry_run=dry_run)
    for model, column in ENCRYPTED_COLUMNS:
        col_report = ColumnReport(table=model.__tablename__, column=column)
        with session_scope() as s:
            attr = getattr(model, column)
            for row in s.execute(select(model).where(attr.is_not(None))).scalars():
                try:
                    renewed = reencrypt_secret(getattr(row, column))
                except InvalidToken:
                    col_report.failed.append(_row_id(row))
                    continue
                if renewed is None:
                    col_report.current += 1
                    continue
                col_report.reencrypted += 1
                if not dry_run:
                    setattr(row, column, renewed)
        report.columns.append(col_report)
    return report
