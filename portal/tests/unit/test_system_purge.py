"""Exclusão definitiva apaga as conversas e mantém auditoria e custo (pentest A-17)."""

from sqlalchemy import func, select

from appaiforge import auth
from appaiforge.db import session_scope
from appaiforge.models import (
    AgentRun, ChatSession, Checkpoint, GateDecision, RunEventRecord, TokenUsage, UserType,
)
from appaiforge.services import system_purge
from appaiforge.services.systems import create_system


def _populate(editor, system) -> None:
    with session_scope() as s:
        chat = ChatSession(system_id=system.id, user_id=editor.id)
        s.add(chat)
        s.flush()
        run = AgentRun(system_id=system.id, user_id=editor.id, chat_session_id=chat.id, prompt="apague tudo")
        s.add(run)
        s.flush()
        s.add(RunEventRecord(run_id=run.id, kind="text", text="resposta do agente"))
        s.add(Checkpoint(system_id=system.id, run_id=run.id, git_sha="a" * 40, message="v1"))
        s.add(TokenUsage(run_id=run.id, system_id=system.id, provider="glm", model="m", cost=1.5))
        s.add(GateDecision(system_id=system.id, run_id=run.id, origin="agente", sql="DELETE FROM t",
                           classification="confirmavel", decision="bloqueada"))


def _count(model, system_id=None) -> int:
    with session_scope() as s:
        query = select(func.count()).select_from(model)
        if system_id is not None:
            query = query.where(model.system_id == system_id)
        return s.execute(query).scalar_one()


def test_apaga_conversas_e_mantem_auditoria_e_custo(clean_db):
    editor = auth.create_user("dono@purge.local", "pw", UserType.editor.value)
    alvo = create_system(editor, "Alvo", "purge-alvo")
    vizinho = create_system(editor, "Vizinho", "purge-vizinho")
    _populate(editor, alvo)
    _populate(editor, vizinho)

    removed = system_purge.purge_conversations(alvo.id)

    assert removed == {"run_events": 1, "agent_telemetry_spans": 0, "checkpoints": 1, "agent_runs": 1, "chat_sessions": 1}
    for model in (ChatSession, AgentRun, Checkpoint):
        assert _count(model, alvo.id) == 0
        assert _count(model, vizinho.id) == 1  # o outro sistema não é tocado
    assert _count(RunEventRecord) == 1
    with session_scope() as s:
        usage = s.execute(select(TokenUsage).where(TokenUsage.system_id == alvo.id)).scalar_one()
        decision = s.execute(select(GateDecision).where(GateDecision.system_id == alvo.id)).scalar_one()
        assert usage.run_id is None and usage.cost == 1.5
        assert decision.run_id is None and decision.sql == "DELETE FROM t"


def test_sistema_sem_conversa_nao_falha(clean_db):
    editor = auth.create_user("dono2@purge.local", "pw", UserType.editor.value)
    system = create_system(editor, "Vazio", "purge-vazio")
    assert sum(system_purge.purge_conversations(system.id).values()) == 0
