"""Rota interna do gateway de saída (change gateway-de-segredos-externos, D9).

O sidecar `<slug>-apigw` envia em lote o registro das chamadas que fez. Autenticado por token de
serviço comparado em tempo constante, como as rotas internas do broker e do gate de banco; nunca
recebe corpos, cabeçalhos nem o valor dos segredos."""

import hmac
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter()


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
