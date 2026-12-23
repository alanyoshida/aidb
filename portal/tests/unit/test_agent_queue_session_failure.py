"""A run nunca fica presa em `running` quando a sessão do agente não pode ser criada."""

import httpx
import pytest

from appaiforge import agent_queue, auth
from appaiforge.agent_queue import AGENT_UNAVAILABLE_SUMMARY, AgentQueue
from appaiforge.db import session_scope
from appaiforge.harness.base import HarnessPort, RunEvent, SessionExpiredError
from appaiforge.models import AgentRun, RunStatus, UserType
from appaiforge.services.systems import create_system
from tests.unit.test_agent_queue_dispatch import _wait_run, fake_workspace  # noqa: F401


def _bad_gateway() -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://agente:4096/session")
    return httpx.HTTPStatusError("502", request=request, response=httpx.Response(502, request=request))


class FlakyHarness(HarnessPort):
    """`failures`: exceções das próximas chamadas a create_session, na ordem."""

    def __init__(self, failures, expire_first_run=False):
        self.failures, self.expire, self.calls = list(failures), expire_first_run, 0

    def create_session(self, system: dict) -> str:
        self.calls += 1
        if self.failures:
            exc = self.failures.pop(0)
            if exc is not None:
                raise exc
        return f"ses_{self.calls}"

    def interrupt(self, system, session_id) -> None:
        pass

    def reply_gate(self, system, session_id, request_id, approve) -> None:
        pass

    def run(self, system, session_id, prompt, on_event) -> None:
        if self.expire:
            self.expire = False
            raise SessionExpiredError(session_id)
        on_event(RunEvent("message", text="pronto"))
        on_event(RunEvent("run_finished"))


@pytest.fixture()
def editor(clean_db, monkeypatch):
    monkeypatch.setattr(agent_queue, "SESSION_RETRY_SECONDS", 0.3)
    monkeypatch.setattr(agent_queue, "SESSION_RETRY_INTERVAL", 0.05)
    return auth.create_user("sessao@t.local", "pw", UserType.editor.value)


def _result(queue, run_id):
    _wait_run(queue, run_id)
    with session_scope() as s:
        run = s.get(AgentRun, run_id)
        return run.status, run.summary, run.finished_at


def test_agente_ainda_subindo_e_esperado(editor, fake_workspace):  # noqa: F811
    harness = FlakyHarness([_bad_gateway(), httpx.ConnectError("recusada")])
    queue = AgentQueue(harness)
    system = create_system(editor, "Sessão", "sessao-subindo")
    status, _, _ = _result(queue, queue.enqueue(system.id, editor.id, "oi").id)
    assert status == RunStatus.succeeded and harness.calls == 3


def test_agente_fora_do_ar_falha_com_aviso_e_a_fila_segue(editor, fake_workspace):  # noqa: F811
    harness = FlakyHarness([_bad_gateway()] * 50)
    queue = AgentQueue(harness)
    system = create_system(editor, "Sessão", "sessao-fora")
    run = queue.enqueue(system.id, editor.id, "oi")
    status, summary, finished = _result(queue, run.id)
    assert (status, summary) == (RunStatus.failed, AGENT_UNAVAILABLE_SUMMARY) and finished is not None
    assert [e.text for e in queue.buffers[run.id].snapshot() if e.kind == "run_error"] == [AGENT_UNAVAILABLE_SUMMARY]
    harness.failures.clear()
    assert _result(queue, queue.enqueue(system.id, editor.id, "de novo").id)[0] == RunStatus.succeeded


def test_erro_que_nao_e_de_disponibilidade_nao_repete(editor, fake_workspace):  # noqa: F811
    harness = FlakyHarness([RuntimeError("resposta inesperada")])
    queue = AgentQueue(harness)
    system = create_system(editor, "Sessão", "sessao-erro")
    status, summary, _ = _result(queue, queue.enqueue(system.id, editor.id, "oi").id)
    assert status == RunStatus.failed and "resposta inesperada" in summary and harness.calls == 1


def test_falha_ao_recriar_sessao_expirada_termina_a_run(editor, fake_workspace):  # noqa: F811
    harness = FlakyHarness([None] + [_bad_gateway()] * 50, expire_first_run=True)
    queue = AgentQueue(harness)
    system = create_system(editor, "Sessão", "sessao-expirada")
    status, summary, _ = _result(queue, queue.enqueue(system.id, editor.id, "oi").id)
    assert (status, summary) == (RunStatus.failed, AGENT_UNAVAILABLE_SUMMARY)


def test_erro_inesperado_antes_do_agente_nao_prende_a_run(editor, fake_workspace, monkeypatch):  # noqa: F811
    from appaiforge import git_sync

    def quebra(*_a):
        raise RuntimeError("defeito")

    queue = AgentQueue(FlakyHarness([]))
    system = create_system(editor, "Sessão", "sessao-antes")
    monkeypatch.setattr(git_sync, "before_run", quebra)
    status, summary, finished = _result(queue, queue.enqueue(system.id, editor.id, "oi").id)
    assert status == RunStatus.failed and summary and finished is not None
