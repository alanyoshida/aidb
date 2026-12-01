"""Imagem de capa do sistema (change capa-e-acoes-no-card-de-sistema, D3).

Só para quem tem sessão e enxerga o sistema (mesmo critério da lista). Sem sessão -> 401;
sem acesso ou sem capa -> 404, para não revelar a existência do sistema."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from . import auth
from .rbac import can_access_system
from .services.systems import get_system_cover

router = APIRouter()


@router.get("/systems/{system_id}/cover")
def system_cover(system_id: str, request: Request) -> Response:
    principal = auth.resolve_principal(request.cookies.get(auth.COOKIE_NAME))
    if principal is None:
        return JSONResponse({"error": "não autenticado"}, status_code=401)
    if not can_access_system(principal, system_id):
        return JSONResponse({"error": "não encontrado"}, status_code=404)
    cover = get_system_cover(system_id)
    if cover is None:
        return JSONResponse({"error": "não encontrado"}, status_code=404)
    content_type, data = cover
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )
