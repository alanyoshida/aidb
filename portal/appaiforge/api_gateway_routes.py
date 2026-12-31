"""Rotas internas do gateway de saída.

O sidecar `<slug>-apigw` busca aqui a configuração e a credencial e envia o registro das chamadas
(change `gateway-credencial-sob-demanda`). Nas rotas `/v1/*`, pedido e resposta são selados com a
chave própria do gateway (`api_gateway_key`): o valor e a chave nunca passam em claro.

`POST /internal/api-gateway/calls` atende os sidecars antigos (change gateway-de-segredos-externos,
D9): token de serviço comparado em tempo constante, como as rotas internas do broker e do gate de
banco, e nunca recebe corpos, cabeçalhos nem o valor dos segredos."""

import hmac
import logging
from collections.abc import Callable

from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

router = APIRouter()

# Maior corpo aceito nas rotas seladas.
_MAX_BODY = 1024 * 1024


def warn_missing_service_token() -> None:
    """Avisa, na subida, que o registro das chamadas será recusado por falta do token. Só onde o driver
    oferece o gateway: sem ele não há chamada, e o aviso apontaria uma falha que não existe."""
    from .config import get_settings
    from .drivers import UnknownDriver, get_driver

    if get_settings().api_gateway_service_token:
        return
    try:
        if not get_driver().supports_api_gateway:
            return
    except UnknownDriver:
        pass  # quem recusa um driver inválido é o provisionamento, não este aviso
    logging.getLogger(__name__).warning(
        "APPAIFORGE_API_GATEWAY_SERVICE_TOKEN não definido: o registro das chamadas do gateway de saída "
        "será recusado (as chamadas em si seguem funcionando)"
    )


@router.post("/internal/api-gateway/calls")
async def api_gateway_calls(request: Request) -> JSONResponse:
    from .config import get_settings
    from .services.external_secrets import record_calls

    expected = get_settings().api_gateway_service_token
    supplied = request.headers.get("x-aidb-apigw-token", "")
    if not expected or not hmac.compare_digest(supplied, expected):
        return JSONResponse({"error": "não autorizado"}, status_code=401)
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001 - payload inválido não deve derrubar o portal
        return JSONResponse({"error": "payload inválido"}, status_code=400)
    if not isinstance(payload, dict) or not payload.get("system_id") or not isinstance(payload.get("calls"), list):
        return JSONResponse({"error": "system_id e calls são obrigatórios"}, status_code=400)
    recorded = record_calls(str(payload["system_id"]), payload["calls"])
    return JSONResponse({"recorded": recorded})


class _UnknownSystem(Exception):
    """O sistema do selo deixou de existir entre abrir o pedido e responder."""


def _unauthorized() -> JSONResponse:
    return JSONResponse({"error": "não autorizado"}, status_code=401)


async def _read_limited(request: Request) -> bytes | None:
    """Corpo do pedido, ou None se passar do limite. Conta o que chega (o Content-Length pode faltar
    ou mentir) e para de ler no primeiro excesso."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > _MAX_BODY:
            return None
    return bytes(body)


async def _sealed(request: Request, op: str, answer: Callable[[str, dict], dict | None]) -> Response:
    """Abre o pedido selado, confere a operação e sela a resposta com a chave que o abriu.

    `answer(system_id, pedido)` roda fora do laço de eventos (usa o banco) e devolve None para pedido
    com campo ausente ou de tipo errado.
    """
    from . import api_gateway_key as key

    body = await _read_limited(request)
    if body is None:
        return JSONResponse({"error": "pedido grande demais"}, status_code=413)
    system_id = request.headers.get("x-aidb-apigw-system", "")
    opened = await run_in_threadpool(key.open_request, system_id, body)
    if opened is None or opened[0].get("op") != op:
        return _unauthorized()
    payload, seal_key = opened
    nonce = payload.get("nonce")
    try:
        reply = await run_in_threadpool(answer, system_id, payload) if isinstance(nonce, str) and nonce else None
    except _UnknownSystem:
        return _unauthorized()
    if reply is None:
        return JSONResponse({"error": "payload inválido"}, status_code=400)
    # `reply`, e nunca `op`: um pedido devolvido ao gateway não passa por resposta
    sealed = key.seal(seal_key, {**reply, "nonce": nonce, "reply": op})
    return Response(sealed, media_type="application/octet-stream")


def _answer_config(system_id: str, payload: dict) -> dict:
    from .services.gateway_delivery import config_for

    config = config_for(system_id)
    if config is None:
        raise _UnknownSystem
    if payload.get("known") == config["revision"]:
        return {"unchanged": True}
    return config


def _answer_credential(system_id: str, payload: dict) -> dict | None:
    from .services.gateway_delivery import credential_for

    alias = payload.get("alias")
    if not isinstance(alias, str):
        return None
    return credential_for(system_id, alias) or {"unavailable": True}


def _answer_calls(system_id: str, payload: dict) -> dict | None:
    from .services.external_secrets import record_calls

    calls = payload.get("calls")
    if not isinstance(calls, list):
        return None
    # o sistema é o da chave: um `system_id` no corpo é ignorado
    return {"recorded": record_calls(system_id, calls)}


@router.post("/internal/api-gateway/v1/config")
async def api_gateway_config(request: Request) -> Response:
    return await _sealed(request, "config", _answer_config)


@router.post("/internal/api-gateway/v1/credential")
async def api_gateway_credential(request: Request) -> Response:
    return await _sealed(request, "credential", _answer_credential)


@router.post("/internal/api-gateway/v1/calls")
async def api_gateway_sealed_calls(request: Request) -> Response:
    return await _sealed(request, "calls", _answer_calls)
