"""Cabeçalhos de segurança das respostas do portal."""

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import auth
from .config import get_settings


# O NiceGUI monta a página com script embutido e compila os componentes no navegador: sem
# 'unsafe-inline' e 'unsafe-eval' o portal não abre. O que a política fecha é a origem externa:
# script, imagem, fonte, conexão e formulário só do próprio portal. Uma imagem de outro site numa
# resposta do agente, por exemplo, não é buscada (levaria dados na URL). `data:` em frame é a prévia
# de arquivo do workspace.
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "connect-src 'self'",
    "frame-src 'self' data:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
])


def broker_token(request: Request) -> str:
    """Token de serviço do broker: só no cabeçalho. Na query string ele ia para access logs e
    traços (pentest A-29)."""
    return request.headers.get("x-aidb-broker-token", "")


def _internal_via_edge(request: Request) -> bool:
    """`/internal/*` são chamados por sidecars, broker e proxies, direto no portal. O que chega
    pela borda traz `X-Forwarded-For`, que o Traefik sempre define: ali esses endpoints não
    existem (pentest A-29). `/internal/edge/` é o forwardAuth, que o próprio Traefik chama."""
    path = request.url.path
    if not path.startswith("/internal/") or path.startswith("/internal/edge/"):
        return False
    return "x-forwarded-for" in request.headers


_NO_ROTATION = ("/internal/", "/_nicegui", "/api/", "/auth/", "/login", "/apps/")


async def _rotate_session(request: Request, response) -> None:
    """Troca o token da sessão quando o navegador abre uma página do portal, único momento em que dá
    para lhe entregar outro cookie."""
    token = request.cookies.get(auth.COOKIE_NAME)
    if (not token or request.method != "GET" or response.status_code != 200
            or "text/html" not in request.headers.get("accept", "") or "set-cookie" in response.headers
            or request.url.path.startswith(_NO_ROTATION)):
        return
    rotated = await run_in_threadpool(auth.rotate_session_token, token)
    if rotated is not None:
        from .auth_routes import set_session_cookie

        set_session_cookie(response, *rotated)


async def security_headers(request: Request, call_next):
    """Cabeçalhos de segurança em toda resposta do portal. `setdefault`: rota que já define o
    seu (capa e logo mandam `nosniff`) não é sobrescrita. HSTS só quando o endereço público é
    HTTPS — em HTTP o navegador o ignora, e num host de desenvolvimento ele atrapalharia."""
    if _internal_via_edge(request):
        return JSONResponse({"error": "não encontrado"}, status_code=404)
    response = await call_next(request)
    await _rotate_session(request, response)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
    if get_settings().public_base_url.startswith("https://"):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response
