"""Chaveiro da chave mestra (change `chaveiro-da-chave-mestra`).

A `APPAIFORGE_SECRET_KEY` nunca é usada diretamente: cada uso recebe uma chave própria, derivada
por HKDF-SHA256 com um contexto (`info`) distinto. Quem obtém a chave de um uso não obtém a do
outro, nem a chave mestra.

O chaveiro tem a chave atual e, opcionalmente, chaves anteriores
(`APPAIFORGE_SECRET_KEY_PREVIOUS`). Só a atual cifra e assina; as anteriores servem para ler o que
já existe, e é isso que permite trocar a chave mestra sem perder os segredos gravados.

Esquema anterior a esta change (lido enquanto `APPAIFORGE_SECRET_KEY_ACCEPT_LEGACY` estiver
ligado, que é o padrão): a cifra usava `SHA-256(chave mestra)` e o token de inferência era assinado
com a própria chave mestra. Nada novo é gravado nesse esquema.

HKDF não alonga uma chave fraca: a proteção contra tentativa e erro vem de a chave mestra ser
aleatória (`openssl rand -hex 32`), não da derivação.
"""

import base64
import hashlib
from dataclasses import dataclass
from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PURPOSE_SECRETS = "secrets-encryption"
PURPOSE_INFERENCE_TOKEN = "inference-token"
PURPOSE_API_GATEWAY = "api-gateway"
PURPOSES = (PURPOSE_SECRETS, PURPOSE_INFERENCE_TOKEN, PURPOSE_API_GATEWAY)

# O prefixo versiona o esquema: mudar a derivação no futuro é trocar "v1", sem colidir com este.
_INFO_PREFIX = "appaiforge/v1/"


def derive_key(master: str, purpose: str) -> bytes:
    """Chave de 32 bytes do uso `purpose`, derivada da chave mestra `master`."""
    if purpose not in PURPOSES:
        raise ValueError(f"uso de chave desconhecido: {purpose!r}")
    hkdf = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=(_INFO_PREFIX + purpose).encode())
    return hkdf.derive(master.encode())


def parse_previous(raw: str | None) -> tuple[str, ...]:
    """Chaves anteriores de `APPAIFORGE_SECRET_KEY_PREVIOUS`: separadas por vírgula, a mais
    recente primeiro; espaços em volta e entradas vazias são ignorados."""
    return tuple(part.strip() for part in (raw or "").split(",") if part.strip())


@dataclass(frozen=True)
class Keyring:
    """Chaves mestras aceitas, a atual primeiro."""

    masters: tuple[str, ...]
    accept_legacy: bool = True

    @property
    def current(self) -> str:
        return self.masters[0]


def build_keyring(current: str, previous: str | None = "", accept_legacy: bool = True) -> Keyring:
    masters = [current]
    for key in parse_previous(previous):
        if key not in masters:
            masters.append(key)
    return Keyring(tuple(masters), accept_legacy)


def current_keyring() -> Keyring:
    from .config import get_settings

    settings = get_settings()
    return build_keyring(settings.secret_key, settings.secret_key_previous, settings.secret_key_accept_legacy)


def _fernet_key(master: str) -> bytes:
    return base64.urlsafe_b64encode(derive_key(master, PURPOSE_SECRETS))


def _legacy_fernet_key(master: str) -> bytes:
    return base64.urlsafe_b64encode(hashlib.sha256(master.encode()).digest())


@lru_cache(maxsize=8)
def _primary_fernet(master: str) -> Fernet:
    return Fernet(_fernet_key(master))


@lru_cache(maxsize=8)
def _secrets_fernet(keyring: Keyring) -> MultiFernet:
    fernets = [Fernet(_fernet_key(m)) for m in keyring.masters]
    if keyring.accept_legacy:
        fernets += [Fernet(_legacy_fernet_key(m)) for m in keyring.masters]
    return MultiFernet(fernets)


def primary_fernet(keyring: Keyring | None = None) -> Fernet:
    """Só a chave de cifra atual: decifrar com ela diz se um valor já está na chave atual."""
    return _primary_fernet((keyring or current_keyring()).current)


def secrets_fernet(keyring: Keyring | None = None) -> MultiFernet:
    """Cifra com a chave atual; decifra com a atual, as anteriores e, se aceito, o esquema antigo."""
    return _secrets_fernet(keyring or current_keyring())


@lru_cache(maxsize=8)
def _inference_token_keys(keyring: Keyring) -> tuple[bytes, ...]:
    keys = [derive_key(m, PURPOSE_INFERENCE_TOKEN) for m in keyring.masters]
    if keyring.accept_legacy:
        keys += [m.encode() for m in keyring.masters]
    return tuple(keys)


def inference_token_keys(keyring: Keyring | None = None) -> tuple[bytes, ...]:
    """Chaves HMAC do token de inferência: a primeira assina, todas validam."""
    return _inference_token_keys(keyring or current_keyring())


@lru_cache(maxsize=8)
def _api_gateway_keys(keyring: Keyring) -> tuple[bytes, ...]:
    return tuple(derive_key(m, PURPOSE_API_GATEWAY) for m in keyring.masters)


def api_gateway_keys(keyring: Keyring | None = None) -> tuple[bytes, ...]:
    """Chaves das quais sai a chave de cada gateway de saída, a atual primeiro. Sem o esquema
    antigo: não existe gateway com chave tirada direto da chave mestra."""
    return _api_gateway_keys(keyring or current_keyring())
