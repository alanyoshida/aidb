#!/usr/bin/env python3
"""Senhas e tokens dos stacks de teste (GitLab e Keycloak), sorteados na máquina de quem testa.

    python3 deploy/e2e_secrets.py     # cria deploy/e2e.env (0600, fora do git); não troca o que já existe

Antes ficavam escritos no repositório: quem subisse um desses stacks numa rede compartilhada, ou
copiasse o realm como modelo, ficaria com credenciais públicas. Para trocar os valores, derrube o
stack com `down -v` e apague o arquivo.
"""

import base64
import hashlib
import os
import secrets
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent / "e2e.env"


def _password_hash(password: str) -> str:
    """Mesmo formato de `appaiforge.security.hash_password`, sem depender do pacote."""
    n, r, p, salt = 2**17, 8, 1, os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=256 * 1024 * 1024)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def _generate() -> dict[str, str]:
    breakglass = secrets.token_urlsafe(18)
    return {
        "E2E_GITLAB_ROOT_PASSWORD": secrets.token_urlsafe(24),
        "E2E_GITLAB_ROOT_TOKEN": "e2e-" + secrets.token_hex(16),
        "E2E_GITLAB_RELEASE_TOKEN": "e2e-" + secrets.token_hex(16),
        "E2E_KEYCLOAK_ADMIN_PASSWORD": secrets.token_urlsafe(18),
        "E2E_KEYCLOAK_USER_PASSWORD": secrets.token_urlsafe(18),
        "E2E_OIDC_CLIENT_SECRET": secrets.token_urlsafe(32),
        "E2E_BREAKGLASS_PASSWORD": breakglass,
        "E2E_BREAKGLASS_PASSWORD_HASH": _password_hash(breakglass),
    }


def load() -> dict[str, str]:
    """Valores do arquivo, criando-o na primeira vez. Aspas simples: o hash tem `$`."""
    if not ENV_FILE.exists():
        with os.fdopen(os.open(ENV_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.writelines(f"{name}='{value}'\n" for name, value in _generate().items())
    pairs = (line.split("=", 1) for line in ENV_FILE.read_text().splitlines() if "=" in line)
    return {name: value.strip("'") for name, value in pairs}


if __name__ == "__main__":
    load()
    print(f"segredos de teste em {ENV_FILE}")
