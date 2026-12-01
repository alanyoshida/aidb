"""Logo do portal (change logo-e-nome-do-portal, D4).

Público de propósito: a tela de login o exibe antes da sessão, e um logo não é segredo.
Só o logo é servido; a URL leva `?v=<versão>`, que muda a cada troca, então o cache é seguro."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse, Response

from .services.branding import get_logo

router = APIRouter()


@router.get("/branding/logo")
def branding_logo() -> Response:
    logo = get_logo()
    if logo is None:
        return JSONResponse({"error": "não encontrado"}, status_code=404)
    content_type, data = logo
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )
