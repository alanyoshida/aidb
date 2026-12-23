"""Unitários do gate na fila (tasks 2.4/2.5): bloqueio automático, aprovação e
recusa do editor, estado awaiting_approval e interrupção com pendência."""

import time

import pytest

from appaiforge import auth, gate
from appaiforge.agent_queue import AgentQueue
from appaiforge.harness.fake import FakeHarness
from appaiforge.models import RunStatus, UserType
from appaiforge.services.systems import create_system


@pytest.fixture()
def fake_env(tmp_path, monkeypatch):
    monkeypatch.setenv("APPAIFORGE_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    monkeypatch.setenv("APPAIFORGE_DYNAMIC_CONFIG_DIR", str(tmp_path / "dynamic"))
    from appaiforge.config import get_settings

    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def _queue(fake_env) -> AgentQueue:
    return AgentQueue(FakeHarness(str(fake_env / "workspaces"), step_delay=0))


def _wait_status(queue, run_id, statuses, timeout=15):
    from appaiforge.db import session_scope
    from appaiforge.models import AgentRun

    deadline = time.time() + timeout
    while time.time() < deadline:
        with session_scope() as s:
            row = s.get(AgentRun, run_id)
            if row is not None and row.status in statuses:
                return row
        time.sleep(0.1)
    with session_scope() as s:
        return s.get(AgentRun, run_id)


def test_truncate_e_bloqueado_sem_intervencao(fake_env, clean_db):
    editor = auth.create_user("g1@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "G", "gate-trunc")
    queue = _queue(fake_env)
    run = queue.enqueue(system.id, editor.id, "por favor TRUNCATE a tabela")

    row = _wait_status(queue, run.id, {RunStatus.succeeded, RunStatus.failed})
    assert row.status == RunStatus.succeeded  # o agente é informado e encerra
    assert "recusada pelo gate" in (row.summary or "")
    decisions = gate.list_decisions(system.id)
    assert decisions and decisions[0]["decision"] == "bloqueada"
    assert run.id not in queue.pending_gates


def test_bloqueio_automatico_emite_span_policy_decision(fake_env, clean_db, finished_spans):
    """capability agent-telemetry: toda decisão do gate de controle (bloqueada/
    aprovada/confirmável decidida) emite um `policy.decision` filho do span
    raiz daquela execução."""
    from appaiforge import telemetry

    editor = auth.create_user("g1b@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "G", "gate-trunc-span")
    queue = _queue(fake_env)
    run = queue.enqueue(system.id, editor.id, "por favor TRUNCATE a tabela")
    _wait_status(queue, run.id, {RunStatus.succeeded, RunStatus.failed})

    spans = [s for s in finished_spans.get_finished_spans() if s.name == "policy.decision"]
    assert len(spans) == 1
    assert spans[0].attributes["decision"] == "bloqueada"
    assert spans[0].context.trace_id == telemetry.run_trace_id(run.id)


def test_delete_em_massa_aguarda_e_e_aprovado_pelo_editor(fake_env, clean_db):
    editor = auth.create_user("g2@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "G", "gate-aprov")
    queue = _queue(fake_env)
    run = queue.enqueue(system.id, editor.id, "agora DELETE SEM WHERE na tabela")

    row = _wait_status(queue, run.id, {RunStatus.awaiting_approval})
    assert row.status == RunStatus.awaiting_approval
    assert run.id in queue.pending_gates
    request_id = queue.pending_gates[run.id]["request_id"]
    assert gate.list_decisions(system.id) == []  # confirmável: nada decidido ainda

    assert queue.decide_gate(run.id, request_id, approve=True, user=editor)
    row = _wait_status(queue, run.id, {RunStatus.succeeded, RunStatus.failed})
    assert row.status == RunStatus.succeeded
    assert "executada com aprovação" in (row.summary or "")
    decisions = gate.list_decisions(system.id)
    assert decisions[0]["decision"] == "aprovada"
    assert decisions[0]["author_id"] == editor.id


def test_recusa_do_editor_notifica_o_agente_e_audita(fake_env, clean_db):
    editor = auth.create_user("g3@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "G", "gate-recusa")
    queue = _queue(fake_env)
    run = queue.enqueue(system.id, editor.id, "agora DELETE SEM WHERE na tabela")

    row = _wait_status(queue, run.id, {RunStatus.awaiting_approval})
    request_id = queue.pending_gates[run.id]["request_id"]

    assert queue.decide_gate(run.id, request_id, approve=False, user=editor)
    row = _wait_status(queue, run.id, {RunStatus.succeeded, RunStatus.failed})
    assert "recusada pelo gate" in (row.summary or "")
    decisions = gate.list_decisions(system.id)
    assert decisions[0]["decision"] == "recusada"


def test_comando_sem_sql_identificavel_e_confirmavel(fake_env, clean_db):
    editor = auth.create_user("g4@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "G", "gate-unknown")
    queue = _queue(fake_env)

    from appaiforge.agent_queue import RunBuffer, RunEvent
    from appaiforge.harness.base import RunEvent as RE

    run_id = "run_manual"
    queue.buffers[run_id] = RunBuffer()
    queue._handle_gate_request(
        {"system_id": system.id, "slug": system.slug},
        run_id, editor.id, editor.email,
        RE("gate_request", text="psql $DATABASE_URL_VENDAS", meta={"request_id": "per_x", "session_id": "s1"}),
        queue.buffers[run_id], "s1",
    )
    assert run_id in queue.pending_gates  # sem SQL identificável -> pergunta ao editor


@pytest.mark.parametrize("approve", [True, False])
def test_decisao_atualiza_status_antes_de_avisar_o_harness(fake_env, clean_db, approve):
    """Corrida achada no E2E: `decide_gate` avisava o harness e só depois voltava a run de
    awaiting_approval para running. Se o worker terminasse a run nesse meio-tempo (harness
    rápido), o `running` sobrescrevia o `succeeded` e a run ficava "executando" para sempre.
    Contrato: quando o harness recebe a decisão, a run já está em running e o evento da decisão
    já está no buffer — e a run termina num estado final."""
    from appaiforge.db import session_scope
    from appaiforge.models import AgentRun

    editor = auth.create_user(f"g-race-{approve}@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "G", f"gate-race-{'a' if approve else 'r'}")
    queue = _queue(fake_env)
    run = queue.enqueue(system.id, editor.id, "agora DELETE SEM WHERE na tabela")
    _wait_status(queue, run.id, {RunStatus.awaiting_approval})
    request_id = queue.pending_gates[run.id]["request_id"]

    seen: dict = {}
    harness = queue.harness_for({"slug": system.slug, "agent_profile": system.agent_profile})
    original = harness.reply_gate

    def spy(system_dict, session_id, req_id, approve):
        with session_scope() as s:
            seen["status"] = s.get(AgentRun, run.id).status
        seen["resolved"] = any(e.kind == "gate_resolved" for e in queue.buffers[run.id].snapshot())
        return original(system_dict, session_id, req_id, approve)

    harness.reply_gate = spy
    assert queue.decide_gate(run.id, request_id, approve=approve, user=editor)
    assert seen == {"status": RunStatus.running, "resolved": True}
    row = _wait_status(queue, run.id, {RunStatus.succeeded, RunStatus.failed})
    assert row.status in (RunStatus.succeeded, RunStatus.failed)


def test_falha_ao_entregar_a_decisao_mantem_a_pendencia(fake_env, clean_db):
    editor = auth.create_user("g-fail@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "G", "gate-fail-deliver")
    queue = _queue(fake_env)
    run = queue.enqueue(system.id, editor.id, "agora DELETE SEM WHERE na tabela")
    _wait_status(queue, run.id, {RunStatus.awaiting_approval})
    request_id = queue.pending_gates[run.id]["request_id"]
    harness = queue.harness_for({"slug": system.slug, "agent_profile": system.agent_profile})
    original = harness.reply_gate

    def boom(*a, **k):
        raise ConnectionError("harness fora do ar")

    harness.reply_gate = boom
    with pytest.raises(ConnectionError):
        queue.decide_gate(run.id, request_id, approve=False, user=editor)
    assert queue.pending_gates[run.id]["request_id"] == request_id
    assert _wait_status(queue, run.id, {RunStatus.awaiting_approval}).status == RunStatus.awaiting_approval
    # o editor consegue decidir de novo quando o harness volta
    harness.reply_gate = original
    assert queue.decide_gate(run.id, request_id, approve=False, user=editor)
    assert _wait_status(queue, run.id, {RunStatus.succeeded, RunStatus.failed}).status in (
        RunStatus.succeeded, RunStatus.failed)


# --- quem decide precisa ter acesso agora (pentest A-37) ---

def _pending(fake_env, slug: str):
    editor = auth.create_user(f"{slug}@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "G", slug)
    queue = _queue(fake_env)
    run = queue.enqueue(system.id, editor.id, "agora DELETE SEM WHERE na tabela")
    _wait_status(queue, run.id, {RunStatus.awaiting_approval})
    return editor, system, queue, run, queue.pending_gates[run.id]["request_id"]


def test_usuario_sem_acesso_ao_sistema_nao_decide_o_gate(fake_env, clean_db):
    from appaiforge.rbac import NotPermitted

    editor, system, queue, run, request_id = _pending(fake_env, "gate-alheio")
    outsider = auth.create_user("fora@t.local", "pw", UserType.editor.value)
    with pytest.raises(NotPermitted):
        queue.decide_gate(run.id, request_id, approve=True, user=outsider)
    assert run.id in queue.pending_gates and gate.list_decisions(system.id) == []
    assert queue.decide_gate(run.id, request_id, approve=False, user=editor)


def test_usuario_desativado_nao_decide_nem_interrompe(fake_env, clean_db):
    from appaiforge.db import session_scope
    from appaiforge.models import User
    from appaiforge.rbac import NotPermitted

    editor, system, queue, run, request_id = _pending(fake_env, "gate-inativo")
    with session_scope() as s:
        s.get(User, editor.id).active = False
    with pytest.raises(NotPermitted):
        queue.decide_gate(run.id, request_id, approve=True, user=editor)  # objeto de antes da desativação
    with pytest.raises(NotPermitted):
        queue.interrupt(run.id, system, actor=editor)
    queue.interrupt(run.id, system)  # limpeza: caminho interno, sem ator


def test_decisao_sem_usuario_e_recusada(fake_env, clean_db):
    from appaiforge.rbac import NotPermitted

    editor, system, queue, run, request_id = _pending(fake_env, "gate-anonimo")
    with pytest.raises(NotPermitted):
        queue.decide_gate(run.id, request_id, approve=True, user=None)
    assert queue.decide_gate(run.id, request_id, approve=False, user=editor)
