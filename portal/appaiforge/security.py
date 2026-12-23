"""Primitivas de segurança: hash de senha (scrypt), cifra de segredos (Fernet)
e token de identidade HMAC para as apps geradas (ADR 0006, 0007)."""

import base64
import hashlib
import hmac
import json
import os
import threading
import time

from cryptography.fernet import InvalidToken, MultiFernet

# Custo do scrypt: N=2^17, r=8 pede ~128 MiB e ~0,5 s por derivação (recomendação OWASP). Os hashes
# antigos (2^14) continuam valendo e são regravados no próximo login de cada conta.
_SCRYPT_N = 2**17
_SCRYPT_R = 8
_SCRYPT_P = 1
# Teto de derivações ao mesmo tempo: sem ele, uma rajada de logins somaria 128 MiB por pedido.
_SCRYPT_SLOTS = threading.BoundedSemaphore(4)
# Parâmetros gravados acima disso não são deste portal; recusar evita gastar memória à toa.
_SCRYPT_MAX_N = 2**20


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    with _SCRYPT_SLOTS:
        return hashlib.scrypt(
            password.encode(), salt=salt, n=n, r=r, p=p, dklen=dklen, maxmem=128 * r * n + 2**20
        )


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = _scrypt(password, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P, 32)
    return "scrypt${}${}${}${}${}".format(
        _SCRYPT_N, _SCRYPT_R, _SCRYPT_P,
        base64.b64encode(salt).decode(), base64.b64encode(dk).decode(),
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt_b64, dk_b64 = stored.split("$")
        if algo != "scrypt" or int(n) > _SCRYPT_MAX_N or int(r) > 32 or int(p) > 4:
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        dk = _scrypt(password, salt, int(n), int(r), int(p), len(expected))
        return hmac.compare_digest(dk, expected)
    except (ValueError, TypeError):
        return False


# Custo dos hashes gravados antes da subida para N=2^17.
_LEGACY_SCRYPT_N = 2**14


def legacy_cost_hash(password: str) -> str:
    """Hash no custo antigo. Só serve para o login gastar o mesmo trabalho em toda recusa
    (`auth.authenticate`); nenhuma senha de verdade é gravada assim."""
    salt = os.urandom(16)
    dk = _scrypt(password, salt, _LEGACY_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, 32)
    return "scrypt${}${}${}${}${}".format(
        _LEGACY_SCRYPT_N, _SCRYPT_R, _SCRYPT_P,
        base64.b64encode(salt).decode(), base64.b64encode(dk).decode(),
    )


def password_needs_rehash(stored: str) -> bool:
    """O hash foi gerado com custo menor que o atual (ou não é um hash deste formato)."""
    try:
        algo, n, r, p, _salt, _dk = stored.split("$")
        return algo != "scrypt" or (int(n), int(r), int(p)) < (_SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    except (ValueError, TypeError):
        return True


def _fernet() -> MultiFernet:
    """Chaveiro da cifra de segredos: cifra com a chave atual e lê também as anteriores e o esquema
    antigo (ver `master_key`)."""
    from . import master_key

    return master_key.secrets_fernet()


def encrypt_secret(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_secret(ciphertext: str) -> str:
    return _fernet().decrypt(ciphertext.encode()).decode()


def reencrypt_secret(ciphertext: str) -> str | None:
    """Recifra com a chave atual um valor cifrado com uma chave anterior ou com o esquema antigo.

    Devolve `None` quando o valor já está na chave atual (nada a fazer) e levanta `InvalidToken`
    quando nenhuma chave do chaveiro o decifra."""
    from . import master_key

    try:
        master_key.primary_fernet().decrypt(ciphertext.encode())
        return None
    except InvalidToken:
        return encrypt_secret(decrypt_secret(ciphertext))


def generate_secret() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def sign_identity_token(secret: str, payload: dict, ttl_seconds: int) -> str:
    """Token curto HMAC-SHA256 (payload.payload_signature, base64url)."""
    body = dict(payload)
    body["exp"] = int(time.time()) + ttl_seconds
    body_b64 = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode()).rstrip(b"=")
    sig = hmac.new(secret.encode(), body_b64, hashlib.sha256).hexdigest()
    return f"{body_b64.decode()}.{sig}"


def verify_identity_token(secret: str, token: str) -> dict | None:
    """Retorna o payload se o token for válido e não expirado; None caso contrário."""
    try:
        body_b64, sig = token.rsplit(".", 1)
        expected = hmac.new(secret.encode(), body_b64.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        padded = body_b64 + "=" * (-len(body_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        if int(payload.get("exp", 0)) < time.time():
            return None
        return payload
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


APP_IDENTITY_ISSUER = "aidb-portal"


def app_identity_audience(slug: str) -> str:
    return f"aidb-app:{slug}"


def sign_app_identity_jwt(secret: str, slug: str, claims: dict, ttl_seconds: int) -> str:
    """JWT HS256 com o segredo do sistema e audiência restrita à app (change add-oidc-sso, D9).

    Segredo por sistema + `aud` impedem que a identidade emitida para uma app valha em
    outra; a app nunca recebe o token do IdP."""
    from joserfc import jwt
    from joserfc.jwk import OctKey

    now = int(time.time())
    body = dict(claims)
    body.update({"iss": APP_IDENTITY_ISSUER, "aud": app_identity_audience(slug), "iat": now,
                 "exp": now + ttl_seconds})
    return jwt.encode({"alg": "HS256", "typ": "JWT"}, body, OctKey.import_key(secret))
