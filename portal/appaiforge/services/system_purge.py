"""O que a exclusão definitiva de um sistema apaga do banco (pentest A-17).

A tela prometia apagar as conversas e nada disso saía do banco. Saem as conversas e o que só
existe por causa delas; fica o que é trilha de auditoria ou custo.
"""

from __future__ import annotations

from sqlalchemy import delete, select, update

from ..db import session_scope
from ..models import (
    AgentRun, AgentTelemetrySpan, ChatSession, Checkpoint, GateDecision, GateRequest, RunEventRecord,
    TokenUsage,
)


def purge_conversations(system_id: str) -> dict[str, int]:
    """Apaga sessões de chat, execuções, eventos, telemetria das execuções e os checkpoints do
    sistema (o repositório que eles apontavam já foi removido).

    Decisões e pedidos do gate e o uso de tokens ficam, sem o vínculo com a execução. A auditoria
    de gestão não é tocada. Devolve quantas linhas saíram de cada tabela.
    """
    runs = select(AgentRun.id).where(AgentRun.system_id == system_id)
    removed: dict[str, int] = {}
    with session_scope() as s:
        for model in (TokenUsage, GateDecision, GateRequest):
            s.execute(update(model).where(model.run_id.in_(runs)).values(run_id=None))
        for model in (RunEventRecord, AgentTelemetrySpan):
            removed[model.__tablename__] = s.execute(delete(model).where(model.run_id.in_(runs))).rowcount
        for model in (Checkpoint, AgentRun, ChatSession):
            removed[model.__tablename__] = s.execute(delete(model).where(model.system_id == system_id)).rowcount
    return removed
