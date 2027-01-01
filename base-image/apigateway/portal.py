"""Cliente do portal para o gateway de saída (change gateway-credencial-sob-demanda, D1).

O caminho até o portal é HTTP numa rede dividida com o container do sistema. Por isso pedido e
resposta são selados com a chave própria do gateway (Fernet), que nunca trafega. O `nonce` prende a
resposta ao pedido, e `reply` impede que um pedido devolvido passe por resposta.

Nenhuma exceção daqui traz a chave, o valor ou o conteúdo aberto.
"""

from __future__ import annotations

import asyncio
import json
import math
import secrets

import httpx
from cryptography.fernet import Fernet


class PortalUnavailable(Exception):
    """Não deu para obter uma resposta confiável: rede, tempo, status, selo ou conteúdo."""


class PortalDenied(Exception):
    """O portal recusou a identidade do gateway (401)."""


_ROUTE_TEXTS = ("alias", "secret_name", "base_url", "header_name", "header_prefix", "credential_revision")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_route(route) -> bool:
    return (isinstance(route, dict) and all(isinstance(route.get(name), str) for name in _ROUTE_TEXTS)
            and _is_int(route.get("max_rpm")))


def _valid_config(reply: dict) -> bool:
    if reply.get("unchanged") is True:
        return True
    routes = reply.get("routes")
    return (isinstance(reply.get("revision"), str) and isinstance(reply.get("internet_enabled"), bool)
            and isinstance(routes, list) and all(_valid_route(r) for r in routes))


def _valid_credential(reply: dict) -> bool:
    if reply.get("unavailable") is True:
        return True
    if not isinstance(reply.get("value"), str) or not isinstance(reply.get("revision"), str):
        return False
    if "expires_in" not in reply:
        return False
    expires_in = reply["expires_in"]
    return expires_in is None or (
        (_is_int(expires_in) or isinstance(expires_in, float)) and math.isfinite(expires_in) and expires_in > 0)


_VALID = {
    "config": _valid_config,
    "credential": _valid_credential,
    "calls": lambda reply: _is_int(reply.get("recorded")),
}


class PortalClient:
    def __init__(self, url: str, system_id: str, key: str, *, timeout: float = 3.0):
        self._base = url.rstrip("/") + "/internal/api-gateway/v1/"
        self._headers = {"x-aidb-apigw-system": system_id, "content-type": "application/octet-stream"}
        self._fernet = Fernet(key)
        self._timeout = timeout
        self._http = httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=timeout)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def call(self, op: str, payload: dict) -> dict:
        """Resposta já conferida (selo, `nonce`, `reply` e campos da operação)."""
        try:
            # o limite do httpx vale por leitura; este vale para a consulta inteira
            return await asyncio.wait_for(self._exchange(op, payload), self._timeout)
        except PortalDenied:
            raise
        except PortalUnavailable as exc:
            reason = str(exc)
        except Exception as exc:  # noqa: BLE001 - qualquer outra falha é portal indisponível
            reason = type(exc).__name__
        # fora do `except`: encadeada, a original levaria junto o conteúdo aberto (JSONDecodeError.doc)
        raise PortalUnavailable(reason)

    async def _exchange(self, op: str, payload: dict) -> dict:
        nonce = secrets.token_hex(16)
        # sem `ensure_ascii`, nenhum caractere ocupa mais de 6 bytes (um emoji escapado ocuparia 12)
        text = json.dumps({**payload, "op": op, "nonce": nonce}, ensure_ascii=False)
        body = self._fernet.encrypt(text.encode())
        response = await self._http.post(self._base + op, content=body, headers=self._headers)
        if response.status_code == 401:
            raise PortalDenied("o portal recusou a chave do gateway")
        if response.status_code != 200:
            raise PortalUnavailable(f"status {response.status_code}")
        reply = json.loads(self._fernet.decrypt(response.content))
        if not isinstance(reply, dict) or reply.get("nonce") != nonce or reply.get("reply") != op:
            raise PortalUnavailable("a resposta não corresponde ao pedido")
        if not _VALID[op](reply):
            raise PortalUnavailable("resposta malformada")
        return reply
