"""Aplicação FastAPI + NiceGUI do portal."""

import hmac
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from nicegui import ui

from . import __version__
from .db import get_engine
from .edge import write_portal_router
from .http_hardening import security_headers
from .models import Base
from .ui import register_pages


def create_app() -> FastAPI:
    from . import telemetry

    telemetry.configure("appaiforge-portal")

    # Sem /docs, /redoc e /openapi.json: eram públicos e listavam os endpoints internos.
    application = FastAPI(
        title="AIDB", version=__version__, telemetry=telemetry.fastapi_telemetry(),
        docs_url=None, redoc_url=None, openapi_url=None,
    )
    application.middleware("http")(security_headers)
    from .auth_routes import router as auth_router

    application.include_router(auth_router)
    from .oidc import router as oidc_router  # também registra a revalidação de sessões oidc

    application.include_router(oidc_router)
    from .edge_auth import router as edge_auth_router

    application.include_router(edge_auth_router)
    from .deploy_routes import router as deploy_router

    application.include_router(deploy_router)
    from .cover_routes import router as cover_router

    application.include_router(cover_router)
    from .branding_routes import router as branding_router

    application.include_router(branding_router)
    from .api_gateway_routes import router as api_gateway_router

    application.include_router(api_gateway_router)
    from .config import get_settings as _settings

    if not _settings().api_gateway_service_token:
        logging.getLogger(__name__).warning(
            "APPAIFORGE_API_GATEWAY_SERVICE_TOKEN não definido: o registro das chamadas do gateway de saída "
            "será recusado (as chamadas em si seguem funcionando)"
        )
    telemetry.instrument_engine(get_engine())  # só o engine do portal (portal-observability-otel, D1)
    Base.metadata.create_all(get_engine())  # Alembic é o caminho normal; create_all garante dev/boot
    from .auth_mode import check_on_boot

    # Antes de qualquer seed: o seed criaria usuários e mascararia uma base nova.
    check_on_boot()
    from .installation import check_docker_host

    check_docker_host()  # produção só em host Docker próprio (add-production-portal-install, D3)
    from .installation import check_production_secrets

    check_production_secrets()  # produção nunca sobe com segredo de exemplo
    from .services.directory import seed_demo_admin, sync_breakglass

    sync_breakglass()
    seed_demo_admin()

    from .services.catalog import ensure_presets

    ensure_presets()

    from .services import litellm_sync

    litellm_sync.sync_all()

    from .agent_queue import reconcile_orphaned_runs

    reconcile_orphaned_runs()

    from .deploy import recover_interrupted

    recover_interrupted()  # implantação interrompida por reinício (add-deploy-only-system, D6)

    telemetry.start_span_cleanup_timer()

    @application.get("/api/health")
    def health() -> JSONResponse:
        return JSONResponse({"status": "ok", "version": __version__})

    @application.get("/internal/inference/context")
    def inference_context_endpoint(request: Request, system_id: str) -> JSONResponse:
        """Contexto de inferência para o broker (autenticado por token de serviço)."""
        from .config import get_settings
        from .services.systems import inference_context

        expected = get_settings().inference_broker_service_token
        supplied = request.headers.get("x-aidb-broker-token", "")
        if not expected or not hmac.compare_digest(supplied, expected):
            return JSONResponse({"error": "não autorizado"}, status_code=401)
        context = inference_context(system_id)
        if context is None:
            return JSONResponse({"error": "sistema não encontrado"}, status_code=404)
        return JSONResponse(context)

    @application.post("/internal/db-gate/audit")
    async def db_gate_audit(request: Request) -> JSONResponse:
        """Modo sombra (task 6.1): classifica e audita sem segurar nada —
        confirmável/bloqueada aqui não impedem a execução, só registram pra
        comparação com os globs do harness (spike S5, task 6.2).

        `enforced=true` no payload (fechamento de lacuna, roteiro de teste
        manual): o proxy já recusou de verdade em modo enforce — vira
        auditoria de "bloqueada", não "sombra"."""
        from .config import get_settings
        from . import gate

        expected = get_settings().db_gate_proxy_service_token
        supplied = request.headers.get("x-aidb-dbgate-token", "")
        if not expected or not hmac.compare_digest(supplied, expected):
            return JSONResponse({"error": "não autorizado"}, status_code=401)
        try:
            payload = await request.json()
        except Exception:  # noqa: BLE001 - payload inválido não deve derrubar o portal
            return JSONResponse({"error": "payload inválido"}, status_code=400)
        system_id = payload.get("system_id")
        sql = payload.get("sql")
        origin = payload.get("origin")
        if not system_id or not sql or origin not in ("agente", "app"):
            return JSONResponse(
                {"error": "system_id, sql e origin ('agente' ou 'app') são obrigatórios"}, status_code=400
            )
        gate_class = gate.record_shadow_decision(
            system_id, sql, origin=origin, connection_name=payload.get("connection_name", ""),
            enforced=bool(payload.get("enforced", False)),
            released=bool(payload.get("released", False)) and origin == "agente",
        )
        return JSONResponse({"classification": gate_class.value})

    @application.post("/internal/inference/usage")
    async def inference_usage_endpoint(request: Request) -> JSONResponse:
        """Callback de uso do LiteLLM (idempotente por id de evento)."""
        from .config import get_settings
        from .services.inference_usage import record_usage

        expected = get_settings().inference_broker_service_token
        supplied = request.headers.get("x-aidb-broker-token") or request.query_params.get("token", "")
        if not expected or not hmac.compare_digest(supplied, expected):
            return JSONResponse({"error": "não autorizado"}, status_code=401)
        try:
            payload = await request.json()
        except Exception:  # noqa: BLE001 - payload inválido não deve derrubar o portal
            return JSONResponse({"error": "payload inválido"}, status_code=400)
        try:
            recorded = record_usage(payload)
        except Exception:  # noqa: BLE001 - FK/uso não atribuível
            return JSONResponse({"error": "uso não registrado"}, status_code=422)
        return JSONResponse({"recorded": recorded})

    register_pages()
    write_portal_router()
    from .health_monitor import start_monitor

    start_monitor()
    from .deploy import start_poller

    start_poller()
    from .provisioning import start_reconcile_loop

    # Containers/Pods ausentes ou divergentes: logo agora e a cada APPAIFORGE_RECONCILE_INTERVAL,
    # em segundo plano para não atrasar a subida (change portal-reconcile-loop, D1)
    start_reconcile_loop()
    ui.run_with(application, title="AIDB")
    return application


app = create_app()
