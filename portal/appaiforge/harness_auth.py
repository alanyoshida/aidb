"""Token de serviço da API do agente, um por sistema (change authenticate-agent-harness-api).

A API do agente (o proxy do supervisor na frente do `opencode serve`, ou o shim do `claude-code`)
só atende quem apresenta o token do sistema. O portal é o único que o conhece: gera na primeira
leitura, guarda cifrado em `systems.harness_token_encrypted` e o envia em toda chamada
(`Authorization: Bearer`). O container recebe no provisionamento só o resumo SHA-256 do token
(`AIDB_HARNESS_TOKEN_SHA256`, change keep-harness-token-out-of-container): o supervisor confere
quem apresenta o token sem nunca tê-lo, e a env do container, que todo processo criado por `exec`
herda, não carrega credencial da API do agente.

Resolvido pelo slug a cada chamada: os dicionários de sistema que circulam pela fila do agente só
carregam slug e perfil, e o token não deve passear neles (acabaria em log ou em evento).
"""

import hashlib

from sqlalchemy import select

from .db import session_scope
from .models import System
from .security import decrypt_secret, encrypt_secret, generate_secret

# Precisa bater com `harness_auth.TOKEN_DIGEST_ENV` do supervisor e com o shim do claude-code.
TOKEN_DIGEST_ENV = "AIDB_HARNESS_TOKEN_SHA256"


def harness_token(slug: str) -> str | None:
    """Token do sistema, gerado e gravado na primeira leitura; None se o sistema não existe.

    A leitura comum (token já existe) não trava nada: é o caminho de toda chamada ao harness.
    Só a geração trava a linha: duas primeiras leituras simultâneas (provisionamento e uma
    chamada ao harness) não podem gravar tokens diferentes, ou o container subiria com um e o
    portal passaria a enviar o outro."""
    with session_scope() as s:
        stored = s.execute(
            select(System.harness_token_encrypted).where(System.slug == slug)
        ).first()
    if stored is None:
        return None
    if stored[0]:
        return decrypt_secret(stored[0])
    with session_scope() as s:
        system = s.execute(select(System).where(System.slug == slug).with_for_update()).scalar_one_or_none()
        if system is None:
            return None
        if not system.harness_token_encrypted:  # outra leitura pode ter gerado enquanto esperávamos
            system.harness_token_encrypted = encrypt_secret(generate_secret())
            s.flush()
        return decrypt_secret(system.harness_token_encrypted)


def token_digest(token: str) -> str:
    """SHA-256 do token, em hexadecimal: o que o container recebe no lugar do token.

    SHA-256 simples basta: o token tem 256 bits aleatórios (`generate_secret`), então o resumo
    não permite recuperá-lo nem testá-lo contra um dicionário."""
    return hashlib.sha256(token.encode()).hexdigest()


def harness_token_digest(slug: str) -> str | None:
    """Resumo do token do sistema (gera o token se ainda não existe); None se o sistema não existe."""
    token = harness_token(slug)
    return token_digest(token) if token else None


def auth_headers(system: dict) -> dict[str, str]:
    """Cabeçalhos de autenticação para uma chamada ao harness do sistema (dict com `slug`).

    Sistema desconhecido fica sem cabeçalho: a chamada segue e o harness a recusa com 401, que é a
    resposta certa para quem não tem token."""
    token = harness_token(system.get("slug", "")) if system.get("slug") else None
    return {"Authorization": f"Bearer {token}"} if token else {}
