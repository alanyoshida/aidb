"""Sincroniza as chaves do catálogo com o LiteLLM (etapa 3, ADR 0020).

O portal continua sendo a fonte única das chaves (cifradas no Postgres, ADR
0007). Quando uma chave ou o catálogo muda (e no boot), o portal acerta os
deployments pela API administrativa do LiteLLM, em segundo plano; o container
do agente nunca vê a chave.
"""

import hashlib
import hmac
import json
import logging
import threading

import httpx
from sqlalchemy import select

from ..config import get_settings
from ..db import session_scope
from ..models import System
from . import catalog, provider_keys

log = logging.getLogger(__name__)

_RETRY_FIRST, _RETRY_MAX = 5.0, 60.0  # segundos entre as tentativas de `sync_in_background`
_background_guard = threading.Lock()
_background: threading.Thread | None = None
_wake = threading.Event()  # encurta a espera entre tentativas quando chega um pedido
_requested = False  # pedido ainda não atendido pela thread; lido e escrito com `_background_guard`


def _litellm_params(provider: dict, model: str, key: str) -> dict:
    pid = provider["id"]
    base = (provider.get("base_url") or "").strip() or None
    if provider["kind"] == "openai-compatible":
        return {"model": f"openai/{model}", "api_key": key, "api_base": base}
    if pid == "glm":
        # Como `openai/`, o LiteLLM recusa o `thinking` que o opencode envia ao GLM. O Claude Code pede
        # raciocínio de outro jeito, que o LiteLLM converte em `reasoning_effort`; a Z.ai não o tem.
        return {
            "model": f"zai/{model}",
            "api_key": key,
            "api_base": base or get_settings().glm_base_url,
            "additional_drop_params": ["reasoning_effort"],
        }
    if pid == "openrouter":
        return {"model": f"openrouter/{model}", "api_key": key}
    if pid == "anthropic":
        return {"model": f"anthropic/{model}", "api_key": key}
    params = {"model": f"openai/{model}", "api_key": key}
    if base:
        params["api_base"] = base
    return params


def deployments_for(provider: dict, key: str) -> list[dict]:
    """Deployments do LiteLLM para os modelos do provedor, com nome que o agente envia."""
    provider_id = provider.get("provider_id") or provider["id"]
    return [
        {
            "model_name": f"{provider_id}/{model}",
            "litellm_params": _litellm_params(provider, model, key),
            "model_info": {"id": f"aidb:{provider_id}/{model}"},
        }
        for model in (provider.get("models") or [])
    ]


def _admin(method: str, path: str, payload: dict | None = None, timeout: float = 10.0) -> httpx.Response:
    settings = get_settings()
    url = f"{settings.litellm_base_url.rstrip('/')}{path}"
    headers = {"Authorization": f"Bearer {settings.litellm_api_key}"}
    return httpx.request(method, url, headers=headers, json=payload, timeout=timeout)


def _enabled() -> bool:
    settings = get_settings()
    # Só sincroniza durante o rollout do broker; com a flag desligada o LiteLLM
    # não é usado e não deve receber chamadas da administração.
    return bool(
        settings.inference_broker_enabled
        and settings.litellm_api_key
        and settings.litellm_base_url
    )


def _fingerprint(deployment: dict) -> str:
    """Muda quando o modelo, o endereço ou a chave mudam, e não revela nenhum deles. Inclui a chave mestra:
    o LiteLLM cifra com ela o que guarda, e trocá-la exige enviar tudo de novo."""
    settings = get_settings()
    secret = f"{settings.secret_key}|{settings.litellm_api_key}".encode()
    return hmac.new(secret, json.dumps(deployment, sort_keys=True).encode(), hashlib.sha256).hexdigest()


def _call(action: str, method: str, path: str, payload: dict | None = None) -> httpx.Response | None:
    """Chama o LiteLLM; None se ele não respondeu a tempo. Sem conexão, a exceção encerra a passada.
    O log não leva o corpo da resposta: o LiteLLM pode repetir nele os parâmetros enviados, com a chave."""
    try:
        response = _admin(method, path, payload)
    except httpx.ConnectError:
        raise
    except httpx.HTTPError as exc:
        log.warning("litellm: falha ao %s: %s", action, type(exc).__name__)
        return None
    if response.status_code >= 400 and not (path == "/model/delete" and response.status_code in (400, 404)):
        log.warning("litellm: falha ao %s: HTTP %s", action, response.status_code)
    return response


def _models_in_use() -> dict[str, set[str]]:
    """Modelos dos sistemas, por provedor: um modelo em uso pode ter saído da lista do provedor."""
    used: dict[str, set[str]] = {}
    with session_scope() as s:
        for provider, model in s.execute(select(System.provider, System.model).distinct()):
            if model:
                used.setdefault(provider, set()).add(model)
    return used


def sync_all() -> bool:
    """Deixa no LiteLLM os modelos, do catálogo e em uso, dos provedores com chave, e só eles: envia os que faltam ou mudaram e
    apaga os demais que o portal enviou. False se sobrou algo para tentar de novo; a recusa (4xx) de um
    modelo não conta, porque repetir não muda nada."""
    if not _enabled():
        return True
    done = True
    wanted: dict[str, dict] = {}
    unreadable: list[str] = []
    in_use = _models_in_use()
    for provider in catalog.list_providers():
        listed = provider.get("models") or []
        provider = {**provider, "models": [*listed, *sorted(in_use.get(provider["id"], set()) - set(listed))]}
        try:
            key = provider_keys._stored_key(provider["id"])
        except Exception as exc:  # noqa: BLE001 - a chave de um provedor não impede o envio dos outros
            log.warning("litellm: chave do provedor %s ilegível: %s", provider["id"], type(exc).__name__)
            unreadable.append(f"aidb:{provider.get('provider_id') or provider['id']}/")
            done = False
            continue
        for deployment in deployments_for(provider, key) if key else []:
            deployment["model_info"]["aidb_fingerprint"] = _fingerprint(deployment)
            wanted[deployment["model_info"]["id"]] = deployment
    try:
        listing = _call("listar os modelos", "GET", "/model/info")
        if listing is None or 400 <= listing.status_code < 500:
            return False
        # sem nenhum modelo, um LiteLLM sem `model_list` responde 500 aqui: envia assim mesmo, e a
        # próxima passada confere o que sobra
        listed_ok = listing.status_code == 200
        done = done and listed_ok
        current = {
            info["id"]: info.get("aidb_fingerprint")
            for info in (item.get("model_info") or {} for item in (listing.json().get("data") or [] if listed_ok else []))
            if str(info.get("id", "")).startswith("aidb:")
        }
        for model_id in current.keys() - wanted.keys():
            if model_id.startswith(tuple(unreadable)):
                continue  # não se sabe se a chave saiu; o modelo fica como está
            response = _call(f"apagar {model_id}", "POST", "/model/delete", {"id": model_id})
            # 400 e 404: já não existia
            done = done and response is not None and response.status_code in (200, 400, 404)
        for model_id, deployment in wanted.items():
            if current.get(model_id) == deployment["model_info"]["aidb_fingerprint"]:
                continue
            _call(f"trocar {model_id}", "POST", "/model/delete", {"id": model_id})
            response = _call(f"enviar {model_id}", "POST", "/model/new", deployment)
            done = done and response is not None and response.status_code < 500
    except httpx.ConnectError:
        log.warning("litellm: sem conexão")
        return False
    return done


def sync_in_background() -> None:
    """Sincroniza tudo fora do chamador e insiste até o LiteLLM aceitar (change broker-no-chart): no
    cluster, portal e LiteLLM sobem juntos, e o LiteLLM demora mais. Uma thread por vez."""
    global _background, _requested
    if not _enabled():
        return
    with _background_guard:
        _requested = True
        _wake.set()
        if _background is not None:
            return
        _background = threading.Thread(target=_sync_until_done, daemon=True, name="litellm-sync")
        _background.start()


def _sync_until_done() -> None:
    global _background, _requested
    wait = _RETRY_FIRST
    while True:
        with _background_guard:
            if not _requested:
                _background = None
                return
            _requested = False
            _wake.clear()
        try:
            done = sync_all()
        except Exception:  # noqa: BLE001 - o banco pode falhar num instante; a próxima volta tenta de novo
            log.exception("litellm: sincronização falhou")
            done = False
        if done:
            continue  # sai, salvo se outro pedido chegou enquanto isto rodava
        with _background_guard:
            _requested = True
        wait = _RETRY_FIRST if _wake.wait(wait) else min(wait * 2, _RETRY_MAX)
