"""O que o gateway de saída busca no portal: as rotas do sistema e, à parte, o valor de cada
credencial (change `gateway-credencial-sob-demanda`). Quem chama são as rotas seladas de
`api_gateway_routes`, já com o sistema provado pela chave do gateway."""

import hashlib
import json

from ..internal_destinations import match
from ..models import System, SystemStatus
from ..security import decrypt_secret
from .external_secrets import _active_apis, _ActiveApi
from .systems import KIND_AGENT, get_system, is_production


def credential_revision(api: _ActiveApi) -> str:
    """Muda quando o alias passa a outro segredo ou quando o valor é trocado."""
    return f"{api.secret_id}:{api.value_updated_at.isoformat()}"


def served_system(system_id: str) -> System | None:
    """O sistema, se o gateway dele pode receber configuração e credencial. Arquivado não pode, nem o
    que tem agente num portal de produção: nenhum dos dois roda. Em provisionamento ou em erro pode,
    porque a app já pode estar no ar."""
    system = get_system(system_id)
    if system is None or system.status == SystemStatus.archived:
        return None
    return None if system.kind == KIND_AGENT and is_production() else system


def config_for(system_id: str) -> dict | None:
    """Rotas ativas e estado da internet, sem valor nenhum; None se o sistema não
    é atendido (`served_system`).

    `revision` resume o restante: o gateway a devolve para saber se algo mudou.
    """
    system = served_system(system_id)
    if system is None:
        return None
    config = {
        "internet_enabled": system.internet_enabled,
        "routes": [
            {
                "alias": a.alias_key.lower(), "secret_name": a.secret_name, "base_url": a.base_url,
                "header_name": a.header_name, "header_prefix": a.header_prefix, "max_rpm": a.max_rpm,
                "credential_revision": credential_revision(a),
                # calculado a cada consulta: tirar o destino da lista o bloqueia no gateway
                "internal": match(a.base_url) is not None,
            }
            for a in _active_apis(system_id)
        ],
    }
    revision = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    return {"revision": revision, **config}


def credential_for(system_id: str, alias: str) -> dict | None:
    """Valor decifrado da API ativa no sistema com esse alias; None se não há ou se o sistema
    não é atendido.

    `expires_in` é None: o valor do catálogo não vence.
    """
    if served_system(system_id) is None:
        return None
    for a in _active_apis(system_id):
        if a.alias_key.lower() == alias:
            return {"value": decrypt_secret(a.value_encrypted), "revision": credential_revision(a),
                    "expires_in": None}
    return None
