"""Chave própria de cada gateway de saída (change `gateway-credencial-sob-demanda`, D1 e D2).

O gateway pede a credencial ao portal numa rede que ele divide com o container do sistema. Por isso
a chave nunca trafega: pedido e resposta são selados com Fernet, e a chave é derivada (sem gravar no
banco):

    base64url(HMAC-SHA256(chave derivada, "apigw:" + system_id + ":" + versão))

A `chave derivada` vem da chave mestra com o contexto do gateway (`master_key`). O portal gera com a
chave mestra atual e aceita também as anteriores do chaveiro, para um gateway criado antes da troca
continuar atendido. A versão fica em `systems.api_gateway_key_version`: somar 1 invalida a anterior.
"""

import base64
import hashlib
import hmac
import json

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select, update

from . import master_key
from .db import session_scope
from .models import System

# Validade de um pedido selado, em segundos.
REQUEST_TTL = 60


def _derive(system_id: str, version: int, key: bytes) -> str:
    message = f"apigw:{system_id}:{version}".encode()
    return base64.urlsafe_b64encode(hmac.new(key, message, hashlib.sha256).digest()).decode()


def emit(system_id: str, version: int) -> str:
    """Chave Fernet do gateway do sistema na versão informada, com a chave mestra atual."""
    return _derive(system_id, version, master_key.api_gateway_keys()[0])


def rotate(system_id: str) -> str:
    """Soma 1 à versão do sistema e devolve a chave nova.

    A soma é feita pelo próprio banco: duas chamadas ao mesmo tempo recebem versões diferentes.
    """
    with session_scope() as s:
        version = s.execute(
            update(System)
            .where(System.id == system_id)
            .values(api_gateway_key_version=System.api_gateway_key_version + 1)
            .returning(System.api_gateway_key_version)
        ).scalar_one_or_none()
    if version is None:
        raise ValueError(f"sistema {system_id} não encontrado")
    return emit(system_id, version)


def fingerprint(key: str) -> str:
    """Impressão digital da chave, para o rótulo do container: identifica sem revelar."""
    return "v1-" + hashlib.sha256(key.encode()).hexdigest()[:16]


def _accepted_keys(system_id: str) -> list[str]:
    """Chaves da versão atual do sistema, uma por chave mestra; vazio se o sistema não existe."""
    with session_scope() as s:
        version = s.execute(
            select(System.api_gateway_key_version).where(System.id == system_id)
        ).scalar_one_or_none()
    if version is None:
        return []
    return [_derive(system_id, version, k) for k in master_key.api_gateway_keys()]


def accepted_fingerprints(system_id: str) -> set[str]:
    return {fingerprint(k) for k in _accepted_keys(system_id)}


def seal(key: str, payload: dict) -> bytes:
    return Fernet(key).encrypt(json.dumps(payload).encode())


def open_request(system_id: str, body: bytes) -> tuple[dict, str] | None:
    """Abre um pedido selado e devolve (conteúdo, chave que abriu), para a resposta usar a mesma.

    None para sistema inexistente, selo inválido ou vencido e conteúdo que não é objeto JSON (inclusive
    aninhado além do que o `json` aguenta).
    """
    for key in _accepted_keys(system_id):
        try:
            content = Fernet(key).decrypt(body, ttl=REQUEST_TTL)
        except InvalidToken:
            continue
        try:
            payload = json.loads(content)
        except (ValueError, RecursionError):
            return None
        return (payload, key) if isinstance(payload, dict) else None
    return None
