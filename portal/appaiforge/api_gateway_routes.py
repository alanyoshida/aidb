"""Rota interna do gateway de saída (change gateway-de-segredos-externos, D9).

O sidecar `<slug>-apigw` envia em lote o registro das chamadas que fez. Autenticado por token de
serviço comparado em tempo constante, como as rotas internas do broker e do gate de banco; nunca
recebe corpos, cabeçalhos nem o valor dos segredos."""

import hmac

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter()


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
