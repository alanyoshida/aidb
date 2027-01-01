"""Sincroniza as chaves do catálogo com o LiteLLM (etapa 3, ADR 0020).

O portal continua sendo a fonte única das chaves (cifradas no Postgres, ADR
0007). Quando uma chave muda (ou no boot), o portal empurra os deployments
para a API administrativa do LiteLLM; o container do agente nunca vê a chave.
"""

import logging
import threading
import time

import httpx

from ..config import get_settings
from . import catalog, provider_keys

log = logging.getLogger(__name__)

_RETRY_FIRST, _RETRY_MAX = 5.0, 60.0  # segundos entre as tentativas de `sync_in_background`
_push_lock = threading.Lock()
_background_guard = threading.Lock()
_background: threading.Thread | None = None
_requested = False  # pedido ainda não atendido pela thread; lido e escrito com `_background_guard`


def _litellm_params(provider: dict, model: str, key: str) -> dict:
    pid = provider["id"]
    base = (provider.get("base_url") or "").strip() or None
    if provider["kind"] == "openai-compatible":
        return {"model": f"openai/{model}", "api_key": key, "api_base": base}
    if pid == "glm":
        return {
            "model": f"openai/{model}",
            "api_key": key,
            "api_base": base or get_settings().glm_base_url,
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


def _admin(method: str, path: str, payload: dict, timeout: float = 10.0) -> httpx.Response:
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


def _delete_deployment(model_name: str, timeout: float = 10.0) -> None:
    try:
        _admin("POST", "/model/delete", {"id": f"aidb:{model_name}"}, timeout=timeout)
    except httpx.HTTPError:
        pass


def sync_provider(provider_id: str, timeout: float = 10.0) -> bool:
    """Empurra os deployments de um provedor com chave cadastrada. False se o LiteLLM não respondeu ou
    falhou, caso em que vale tentar de novo; uma recusa dele (4xx) só vai para o log, porque repetir
    não muda nada."""
    if not _enabled():
        return True
    provider = catalog.get_provider(provider_id)
    if provider is None:
        return True
    with _push_lock:  # a chave é lida com a trava: uma remoção ao mesmo tempo não é desfeita
        key = provider_keys._stored_key(provider_id)
        if not key:
            return True
        for deployment in deployments_for(provider, key):
            name = deployment["model_name"]
            _delete_deployment(name, timeout=timeout)
            try:
                response = _admin("POST", "/model/new", deployment, timeout=timeout)
            except httpx.HTTPError as exc:
                log.warning("litellm: falha ao sincronizar %s: %s", name, type(exc).__name__)
                return False
            if response.status_code >= 500:
                log.warning("litellm: falha ao sincronizar %s: HTTP %s", name, response.status_code)
                return False
            if response.status_code >= 400:
                # sem o corpo: o LiteLLM pode repetir nele os parâmetros enviados, com a chave
                log.error("litellm: recusou %s: HTTP %s", name, response.status_code)
    return True


def remove_provider(provider_id: str, timeout: float = 3.0) -> None:
    """Remove os deployments de um provedor que teve a chave removida."""
    if not _enabled():
        return
    provider = catalog.get_provider(provider_id)
    if provider is None:
        return
    with _push_lock:
        for deployment in deployments_for(provider, key="removed"):
            _delete_deployment(deployment["model_name"], timeout=timeout)


def sync_all(timeout: float = 3.0) -> bool:
    """Sincroniza todos os provedores com chave. Para no primeiro que falhar e devolve False."""
    if not _enabled():
        return True
    return all(
        sync_provider(provider["id"], timeout=timeout)
        for provider in catalog.list_providers()
        if provider_keys._stored_key(provider["id"])
    )


def sync_in_background() -> None:
    """Sincroniza tudo fora do chamador e insiste até o LiteLLM aceitar (change broker-no-chart): no
    cluster, portal e LiteLLM sobem juntos, e o LiteLLM demora mais. Uma thread por vez."""
    global _background, _requested
    if not _enabled():
        return
    with _background_guard:
        _requested = True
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
        try:
            done = sync_all()
        except Exception:  # noqa: BLE001 - o banco pode falhar num instante; a próxima volta tenta de novo
            log.exception("litellm: sincronização falhou")
            done = False
        if done:
            continue  # sai, salvo se outro pedido chegou enquanto isto rodava
        with _background_guard:
            _requested = True
        time.sleep(wait)
        wait = min(wait * 2, _RETRY_MAX)
