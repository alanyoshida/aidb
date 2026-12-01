"""Validação de imagens enviadas ao portal (capa de sistema, logo da marca).

O formato é identificado pela assinatura do arquivo — nunca pelo nome nem pelo tipo declarado
no envio. SVG fica de fora de propósito: servido direto, executa script."""

PNG = "image/png"
JPEG = "image/jpeg"
WEBP = "image/webp"

FORMATOS_ACEITOS = "PNG, JPEG ou WebP"


class InvalidImage(Exception):
    """Arquivo que não é PNG, JPEG ou WebP."""


class ImageTooLarge(Exception):
    """Arquivo acima do limite de tamanho."""


def detect_content_type(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return WEBP
    return None


def validate_image(data: bytes, max_bytes: int) -> str:
    """Devolve o tipo detectado ou levanta `ImageTooLarge`/`InvalidImage` com mensagem para a UI."""
    if len(data) > max_bytes:
        raise ImageTooLarge(f"imagem acima do limite de {max_bytes // (1024 * 1024)} MB")
    content_type = detect_content_type(data)
    if content_type is None:
        raise InvalidImage(f"formato não aceito — use {FORMATOS_ACEITOS}")
    return content_type
