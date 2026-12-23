"""Cabeçalhos de segurança das respostas do portal."""

from fastapi import Request

from .config import get_settings


async def security_headers(request: Request, call_next):
    """Cabeçalhos de segurança em toda resposta do portal. `setdefault`: rota que já define o
    seu (capa e logo mandam `nosniff`) não é sobrescrita. HSTS só quando o endereço público é
    HTTPS — em HTTP o navegador o ignora, e num host de desenvolvimento ele atrapalharia."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if get_settings().public_base_url.startswith("https://"):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response
