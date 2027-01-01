"""Fila de execução: um agente por sistema por vez (spec agent-harness).

Runs enfileiradas por ordem de chegada; worker por sistema executa em série.
Eventos vão para assinantes em memória (chat) e o resumo persiste na run.
"""

import json
import logging
import re
import threading
import time
from collections import deque

import httpx
from sqlalchemy import select

from . import telemetry
from .config import get_settings
from .db import session_scope
from .harness.base import HarnessPort, RunEvent, SessionExpiredError
from .harness.claude_code import ClaudeCodeHarness
from .harness.fake import FakeHarness
from .harness.opencode import OpencodeHarness
from .models import AgentRun, ChatSession, RunStatus, TokenUsage, System, User, utcnow

log = logging.getLogger(__name__)


def _resume_run(run_id: str) -> None:
    """awaiting_approval -> running num UPDATE condicional e atômico: nunca sobrescreve um estado
    final que o worker já tenha gravado."""
    from sqlalchemy import update

    with session_scope() as s:
        s.execute(
            update(AgentRun)
            .where(AgentRun.id == run_id, AgentRun.status == RunStatus.awaiting_approval)
            .values(status=RunStatus.running)
        )


def _pause_run(run_id: str) -> None:
    """running -> awaiting_approval (só quando a entrega da decisão ao harness falhou)."""
    from sqlalchemy import update

    with session_scope() as s:
        s.execute(
            update(AgentRun)
            .where(AgentRun.id == run_id, AgentRun.status == RunStatus.running)
            .values(status=RunStatus.awaiting_approval)
        )


def _policy_decision_span(run_id: str, classification: str, decision: str) -> None:
    """Span curto (abre e encerra na hora) para uma decisão do gate de
    destrutivas no controle do próprio portal — não leva o SQL (fica só em
    `GateDecision`, com controle de acesso próprio; o span é mais aberto)."""
    span = telemetry.start_child_span(
        run_id, "policy.decision", attributes={"classification": classification, "decision": decision}
    )
    span.end()


# Eventos que mostram que o agente respondeu algo; sem nenhum deles, a execução não foi sucesso.
_ASSISTANT_KINDS = ("message", "file_edited", "command_run", "usage")
NO_RESPONSE_SUMMARY = "o provedor de LLM não retornou resposta (verifique chave, saldo e modelo configurados)"
AGENT_UNAVAILABLE_SUMMARY = "o agente deste sistema não respondeu; espere alguns segundos e envie de novo"
INTERNAL_FAILURE_SUMMARY = "a execução falhou por um erro interno do portal; envie de novo"

# O container acabou de subir ou foi recriado: o proxy do harness recusa a conexão ou responde 502 até
# o agente escutar.
SESSION_RETRY_SECONDS = 30.0
SESSION_RETRY_INTERVAL = 1.0


class AgentUnavailable(Exception):
    """O agente não respondeu dentro do prazo de espera."""


def _agent_not_ready(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (502, 503)
    return isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))


def _fail_stranded_run(run_id: str) -> None:
    """Termina como falha a run que o worker abandonou por um erro; não toca num estado final."""
    from sqlalchemy import update

    with session_scope() as s:
        s.execute(
            update(AgentRun)
            .where(AgentRun.id == run_id, AgentRun.status.in_([RunStatus.running, RunStatus.awaiting_approval]))
            .values(status=RunStatus.failed, summary=INTERNAL_FAILURE_SUMMARY, finished_at=utcnow())
        )


def reconcile_orphaned_runs() -> int:
    """Marca como falhas as runs 'running'/'awaiting_approval' sem worker vivo.

    Chamada no boot do portal: um restart do processo mata as threads worker,
    mas o status da run no banco fica preso em 'running' para sempre — sem
    isso, a fila daquele sistema trava e nenhuma run nova é processada.
    Retorna a quantidade de runs recuperadas.
    """
    with session_scope() as s:
        stuck = s.execute(
            select(AgentRun).where(AgentRun.status.in_([RunStatus.running, RunStatus.awaiting_approval]))
        ).scalars().all()
        for run in stuck:
            run.status = RunStatus.failed
            run.summary = "execução interrompida por reinício do portal"
            run.finished_at = utcnow()
        count = len(stuck)
    if count:
        log.warning("reconciliação: %d run(s) órfã(s) marcada(s) como falha no boot", count)
    return count


_REDACT_PATTERNS = [
    # connection strings com credencial: postgresql://user:senha@host -> ***@host
    (re.compile(r"(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://([^:/@\s]+):([^@\s]+)@"), r"\1:***@"),
    # senhas/chaves/tokens em querystring, envs e flags
    (re.compile(r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|api[_-]?key|senha)\s*[=:]\s*\"?[^\s&\"']+\"?"), r"\1=***"),
]


def _derive_title(prompt: str, max_chars: int = 50) -> str:
    """Título automático de sessão: primeiras palavras do prompt, até max_chars."""
    text = prompt.strip()
    if len(text) <= max_chars:
        return text
    truncated = text[:max_chars]
    last_space = truncated.rfind(" ")
    if last_space > 0:
        truncated = truncated[:last_space]
    return truncated + "…"


def redact(text: str) -> str:
    """Mascara credenciais em textos que vão para o chat/auditoria (spec db-connections:
    nenhum evento contém senha ou connection string completa)."""
    if not text:
        return text
    for pattern, replacement in _REDACT_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _event_key(event: RunEvent) -> tuple:
    """Identidade de um evento para deduplicação (ver _dispatch): o harness opencode
    reemite o mesmo estado de uma tool call (ou o mesmo uso de tokens) em updates
    sucessivos do SSE — sem isso, o mesmo comando/uso aparece repetido no chat e na
    auditoria (TokenUsage somado em dobro)."""
    try:
        meta_repr = json.dumps(event.meta or {}, sort_keys=True, default=str)
    except TypeError:
        meta_repr = repr(event.meta)
    return (event.kind, event.text, meta_repr)


class RunBuffer:
    """Buffer thread-safe dos eventos de uma run para assinantes (chat UI)."""

    def __init__(self):
        self.events: deque[RunEvent] = deque(maxlen=500)
        self.lock = threading.Lock()

    def push(self, event: RunEvent) -> None:
        with self.lock:
            self.events.append(event)

    def snapshot(self) -> list[RunEvent]:
        with self.lock:
            return list(self.events)


class AgentQueue:
    def __init__(self, harness: HarnessPort):
        self.harness = harness
        self.buffers: dict[str, RunBuffer] = {}
        self.pending_gates: dict[str, dict] = {}  # run_id -> pedido de gate pendente
        self.pending_questions: dict[str, dict] = {}  # run_id -> pergunta do agente pendente (ferramenta question)
        self.trace_contexts: dict[str, object] = {}  # run_id -> span raiz `agent.run` aberto (telemetry.py)
        self._workers: set[str] = set()
        self._lock = threading.Lock()
        self._harness_cache: dict[str, HarnessPort] = {}
        self._harness_cache_lock = threading.Lock()

    def harness_for(self, system) -> HarnessPort:
        """`HarnessPort` para este sistema, pelo `harness_protocol` do seu
        perfil (change generalize-agent-runtime-plumbing, spec agent-runtime
        - "Driver do portal dirigido pelo perfil"). `system` aceita tanto um
        `System` do ORM quanto um dict com `agent_profile` (ex.:
        `system_dict`) - nenhuma implementação de harness guarda estado por
        sistema, então uma instância por protocolo (não por sistema) já
        atende qualquer número de sistemas concorrentes.

        O harness injetado no construtor (`self.harness`) é o fallback para
        o protocolo do perfil padrão da plataforma - cobre tanto o modo
        `fake` (E2E determinístico) quanto qualquer harness de teste
        injetado diretamente, já que todo sistema sem perfil explícito usa
        o perfil padrão. Só um perfil com um protocolo DIFERENTE do padrão
        passa a ser resolvido via `HARNESS_IMPLEMENTATIONS`."""
        from .agent_profiles import get_profile

        name = system.get("agent_profile") if isinstance(system, dict) else getattr(system, "agent_profile", None)
        protocol = get_profile(name)["harness_protocol"]
        if protocol == get_profile(None)["harness_protocol"]:
            return self.harness
        with self._harness_cache_lock:
            instance = self._harness_cache.get(protocol)
            if instance is None:
                try:
                    factory = HARNESS_IMPLEMENTATIONS[protocol]
                except KeyError:
                    raise UnknownHarnessProtocol(f"protocolo de harness '{protocol}' sem implementação registrada")
                instance = factory()
                self._harness_cache[protocol] = instance
            return instance

    def _end_run_span(self, run_id: str, outcome: str) -> None:
        span = self.trace_contexts.pop(run_id, None)
        if span is not None:
            span.set_attribute("outcome", outcome)
            span.end()

    def enqueue(self, system_id: str, user_id: str, prompt: str, chat_session_id: str | None = None) -> AgentRun:
        with session_scope() as s:
            user = s.get(User, user_id)
            user_email = user.email if user is not None else ""
            if chat_session_id is not None:
                chat = s.get(ChatSession, chat_session_id)
                if chat is None or chat.system_id != system_id or chat.user_id != user_id:
                    chat = None
            else:
                chat = None
            if chat is None:
                title = _derive_title(prompt)
                chat = ChatSession(system_id=system_id, user_id=user_id, title=title)
                s.add(chat)
                s.flush()
            run = AgentRun(system_id=system_id, user_id=user_id, user_email=user_email, chat_session_id=chat.id, prompt=prompt)
            s.add(run)
            s.flush()
            s.expunge(run)

        self._kick(system_id)
        return run

    def system_state(self, system_id: str) -> dict:
        """Estado da fila para exibição: run corrente + fila de espera.

        `running_session_id` existe pra quem exibe várias sessões de chat do
        mesmo sistema (UI) distinguir "a run corrente é desta sessão que estou
        vendo" de "o sistema está ocupado numa sessão diferente" — o sistema só
        processa uma run por vez, então a run corrente sempre pertence a UMA
        sessão só, nunca à sessão que o editor porventura esteja olhando."""
        with session_scope() as s:
            runs = s.execute(
                select(AgentRun)
                .where(
                    AgentRun.system_id == system_id,
                    AgentRun.status.in_([RunStatus.queued, RunStatus.running, RunStatus.awaiting_approval]),
                )
                .order_by(AgentRun.created_at)
            ).scalars().all()
            out = {"running": None, "running_session_id": None, "queued": []}
            for r in runs:
                if r.status in (RunStatus.running, RunStatus.awaiting_approval) and out["running"] is None:
                    out["running"] = r.id
                    out["running_session_id"] = r.chat_session_id
                elif r.status == RunStatus.queued:
                    out["queued"].append(r.id)
            return out

    def _kick(self, system_id: str) -> None:
        with self._lock:
            if system_id in self._workers:
                return  # worker atual vai pegar a próxima da fila ao terminar
            with session_scope() as s:
                next_run = s.execute(
                    select(AgentRun.id)
                    .where(AgentRun.system_id == system_id, AgentRun.status == RunStatus.queued)
                    .order_by(AgentRun.created_at)
                    .limit(1)
                ).scalar_one_or_none()
            if next_run is None:
                return
            self._workers.add(system_id)
        threading.Thread(target=self._work, args=(system_id, next_run), daemon=True, name=f"agent-{system_id}").start()

    def _work(self, system_id: str, run_id: str) -> None:
        while True:
            try:
                self._execute(system_id, run_id)
            except Exception:
                # falha de UMA run não pode matar o worker do sistema
                log.exception("execução da run %s falhou no worker", run_id)
                try:
                    _fail_stranded_run(run_id)
                    self._end_run_span(run_id, "error")
                except Exception:
                    log.exception("não foi possível encerrar a run %s", run_id)
            with self._lock:
                with session_scope() as s:
                    next_run = s.execute(
                        select(AgentRun.id)
                        .where(AgentRun.system_id == system_id, AgentRun.status == RunStatus.queued)
                        .order_by(AgentRun.created_at)
                        .limit(1)
                    ).scalar_one_or_none()
                if next_run is None:
                    self._workers.discard(system_id)
                    return
                run_id = next_run

    def _create_session(self, system_dict: dict) -> str:
        """Cria a sessão no agente, esperando por ele se ainda estiver subindo."""
        deadline = time.monotonic() + SESSION_RETRY_SECONDS
        while True:
            try:
                return self.harness_for(system_dict).create_session(system_dict)
            except Exception as exc:
                if not _agent_not_ready(exc):
                    raise
                if time.monotonic() >= deadline:
                    raise AgentUnavailable(AGENT_UNAVAILABLE_SUMMARY) from exc
            time.sleep(SESSION_RETRY_INTERVAL)

    def _execute(self, system_id: str, run_id: str) -> None:
        from . import checkpoints, guidelines

        with session_scope() as s:
            run = s.get(AgentRun, run_id)
            system = s.get(System, system_id)
        if run is None or system is None:
            # run apagada sob o worker (ex.: reset da suíte E2E) — segue para a próxima
            log.warning("run %s/system %s não existem mais", run_id, system_id)
            self.pending_gates.pop(run_id, None)
            self.buffers.pop(run_id, None)
            return
        with session_scope() as s:
            run = s.get(AgentRun, run_id)
            system = s.get(System, system_id)
            run.status = RunStatus.running
            run.started_at = utcnow()
            system_dict = {
                "system_id": system.id, "slug": system.slug, "provider": system.provider, "model": system.model,
                "agent_profile": system.agent_profile,
            }
            # sem expunge aqui: expurgar antes do commit descartaria o UPDATE de status

        # guidelines vigentes entram no workspace antes da execução (spec agent-harness).
        # Sob o driver Kubernetes, materialize() escreve via exec e pode levantar
        # WorkspaceWriteError (timeout de prontidão do container, falha do exec) — subclasse de
        # OSError (change `fix-k8s-workspace-materialize-delete`), então já cai aqui, degradando
        # a run exatamente como uma falha de escrita local sob o driver Docker.
        # Repositório remoto (change add-system-git-remote, design D6): traz para o workspace o que
        # entrou na branch de trabalho antes de acionar o agente. Roda ANTES de materializar as
        # guidelines, que o portal reescreve no workspace a cada execução e que senão contariam
        # como alteração não salva. Com alterações sem checkpoint e commits a trazer, a execução
        # não começa e o chat explica o motivo.
        from . import git_sync

        with session_scope() as s:
            fresh_system = s.get(System, system_id)
            run_user = s.get(User, run.user_id) if run.user_id else None
            s.expunge(fresh_system)
            if run_user is not None:
                s.expunge(run_user)
        blocked = git_sync.before_run(fresh_system, run_user)

        if not blocked:
            try:
                guidelines.materialize(system)
            except OSError:
                log.warning("não foi possível materializar AGENTS.md para %s", system.slug)

        buffer = RunBuffer()
        self.buffers[run_id] = buffer
        self.trace_contexts[run_id] = telemetry.start_run_root_span(
            run_id, {"run_id": run_id, "system_id": system_id, "chat_session_id": run.chat_session_id or ""}
        )

        # Resolve sessão opencode: reutiliza existente salvo no ChatSession ou cria nova.
        with session_scope() as s:
            ar = s.get(AgentRun, run_id)
            cs = s.get(ChatSession, ar.chat_session_id) if ar.chat_session_id else None
            existing_session_id = cs.harness_session_id if cs else None
            needs_reset = bool(cs and cs.context_reset)

        session_error: Exception | None = None
        session_id = existing_session_id
        if not blocked and (needs_reset or not existing_session_id):
            if needs_reset:
                buffer.push(RunEvent("session_context_reset", text="Contexto do agente reiniciado (container recriado)"))
            try:
                session_id = self._create_session(system_dict)
            except Exception as exc:
                log.exception("run %s: não foi possível criar a sessão do agente", run_id)
                session_error = exc

        if not blocked and session_error is None:
            with session_scope() as s:
                ar = s.get(AgentRun, run_id)
                cs = s.get(ChatSession, ar.chat_session_id) if ar and ar.chat_session_id else None
                if cs is not None:
                    cs.harness_session_id = session_id
                    cs.context_reset = False

        # Por kind, não por slot único: um "command_run" repetido com um
        # "tool_output"/"usage" (ambos silenciosos no chat, _QUIET_KINDS) no
        # meio continuava passando pelo dedup, porque o slot único só lembra
        # do ÚLTIMO evento despachado, de qualquer kind — achado ao vivo do
        # critique (mesmo "comando: ..." duplicado no log de debug, com um
        # evento invisível no meio quebrando a memória do dedup).
        last_dispatched: dict = {}
        # call_id -> span `tool.*` aberto (ver bloco "status" em _dispatch);
        # qualquer um que sobrar no fim da run é encerrado como "incomplete".
        open_tool_spans: dict = {}

        def on_event(event: RunEvent) -> None:
            try:
                _dispatch(event)
            except Exception:
                log.exception("falha ao tratar evento %s da run %s", event.kind, run_id)
                buffer.push(RunEvent("run_error", text=f"falha interna no portal ao tratar {event.kind}"))

        def _dispatch(event: RunEvent) -> None:
            event.text = redact(event.text)
            if event.meta.get("command"):
                event.meta["command"] = redact(event.meta["command"])
            if event.kind == "gate_request":
                self._handle_gate_request(system_dict, run_id, run.user_id, run.user_email, event, buffer, session_id)
                return
            if event.kind == "question_asked":
                self._handle_question_asked(system_dict, run_id, event, buffer, session_id)
                return
            # tool em progresso: opencode manda o "pending" antes de preencher o comando —
            # nada para mostrar ainda (o próximo update deste mesmo comando chega em seguida)
            if event.kind == "command_run" and not (event.meta.get("command") or "").strip():
                return
            # opencode também reemite "usage" com zeros depois do uso real do mesmo turno
            if event.kind == "usage" and not (event.meta.get("input_tokens") or event.meta.get("output_tokens")):
                return
            # opencode reemite o mesmo estado (ex.: a cada tick de uma tool em andamento,
            # ou o mesmo "usage" duas vezes) — sem isto, o comando aparece duplicado no
            # chat e o uso de tokens é contado em dobro na auditoria. Compara só contra o
            # último evento do MESMO kind (não o último de qualquer kind): um "tool_output"
            # ou "usage" silencioso entre dois "command_run" iguais não deve resetar a
            # memória do dedup pro kind que importa.
            # fim sem nenhuma resposta do agente (chave sem saldo/rejeitada, modelo inexistente):
            # vira erro já aqui, para o chat mostrar o motivo em vez de "execução concluída"
            if event.kind == "run_finished" and not any(
                e.kind in _ASSISTANT_KINDS for e in buffer.snapshot()
            ):
                event = RunEvent("run_error", text=NO_RESPONSE_SUMMARY)
            key = _event_key(event)
            if last_dispatched.get(event.kind) == key:
                return
            last_dispatched[event.kind] = key
            buffer.push(event)
            if event.kind in ("command_run", "file_edited", "tool_output"):
                call_id = event.meta.get("call_id") or ""
                if call_id:
                    tool = event.meta.get("tool") or event.kind
                    status = event.meta.get("status") or ""
                    # valores reais observados do opencode: "running" (bash) e
                    # "completed" — "pending" também é tratado como abertura
                    # (achado ao vivo: a suposição inicial, baseada só no
                    # comentário do harness, era "pending"/"completed"; o
                    # opencode manda "running" de verdade).
                    if status and status != "completed":
                        if call_id not in open_tool_spans:
                            open_tool_spans[call_id] = telemetry.start_child_span(
                                run_id, f"tool.{tool}", attributes={"tool": tool, "call_id": call_id}
                            )
                    else:
                        span = open_tool_spans.pop(call_id, None)
                        if span is not None:
                            if event.meta.get("command"):
                                span.set_attribute("command", event.meta["command"])
                            if event.meta.get("file"):
                                span.set_attribute("file", event.meta["file"])
                            span.set_attribute("status", status)
                            span.end()
            # com o broker, o uso vem do LiteLLM (`record_usage`): gravar aqui também somaria em dobro
            if event.kind == "usage" and not get_settings().inference_broker_enabled:
                # nem todo provedor reporta modelo no evento; cai para o config do sistema
                provider = event.meta.get("provider") or system_dict["provider"]
                model = event.meta.get("model") or system_dict["model"]
                with session_scope() as s_:
                    s_.add(TokenUsage(
                        run_id=run_id,
                        system_id=system_id,
                        user_id=run.user_id,
                        user_email=run.user_email,
                        provider=provider,
                        model=model,
                        input_tokens=event.meta.get("input_tokens", 0),
                        output_tokens=event.meta.get("output_tokens", 0),
                    ))

        harness = self.harness_for(system_dict)
        final: RunEvent | None = None
        try:
            if blocked:
                # motivo escrito para o editor (não é detalhe técnico): aparece no chat
                buffer.push(RunEvent("run_blocked", text=blocked))
            elif session_error is not None:
                buffer.push(RunEvent("run_error", text=str(session_error)))
            else:
                harness.run(system_dict, session_id, run.prompt, on_event)
        except SessionExpiredError:
            # sessão morta detectada ao enviar: reinicia com nova sessão e reexecuta
            log.warning("sessão opencode expirada na run %s; criando nova sessão", run_id)
            buffer.push(RunEvent("session_context_reset", text="Contexto do agente reiniciado (sessão expirada)"))
            try:
                session_id = self._create_session(system_dict)
                with session_scope() as s:
                    ar = s.get(AgentRun, run_id)
                    cs = s.get(ChatSession, ar.chat_session_id) if ar and ar.chat_session_id else None
                    if cs is not None:
                        cs.harness_session_id = session_id
                        cs.context_reset = False
                harness.run(system_dict, session_id, run.prompt, on_event)
            except Exception as exc:
                log.exception("run %s falhou após reinício de sessão", run_id)
                buffer.push(RunEvent("run_error", text=str(exc)))
        except Exception as exc:
            log.exception("run %s falhou no harness", run_id)
            buffer.push(RunEvent("run_error", text=str(exc)))
        for event in reversed(buffer.snapshot()):
            if event.kind in ("run_error", "run_interrupted", "run_blocked"):
                final = event
                break
        if final is None:
            for event in reversed(buffer.snapshot()):
                if event.kind == "run_finished":
                    final = event
                    break

        for span in open_tool_spans.values():
            span.set_attribute("outcome", "incomplete")
            span.end()
        open_tool_spans.clear()

        with session_scope() as s:
            run = s.get(AgentRun, run_id)
            if run is None:
                self._end_run_span(run_id, "error")
                return  # run apagada sob o worker (reset) — nada a persistir
            if final is not None and final.kind == "run_interrupted":
                run.status = RunStatus.interrupted
            elif final is not None and final.kind in ("run_error", "run_blocked"):
                run.status = RunStatus.failed
                run.summary = final.text
            elif final is not None:
                assistant_events = [e for e in buffer.snapshot() if e.kind in _ASSISTANT_KINDS]
                if not assistant_events:
                    # provedor não produziu nada (ex.: chave sem saldo/rejeitada) — não é sucesso
                    run.status = RunStatus.failed
                    run.summary = NO_RESPONSE_SUMMARY
                else:
                    run.status = RunStatus.succeeded
                    run.summary = final.meta.get("summary") or next(
                        (e.text for e in reversed(buffer.snapshot()) if e.kind == "message"), ""
                    )
            else:
                run.status = RunStatus.failed
                run.summary = "execução terminou sem conclusão"
            run.finished_at = utcnow()
            succeeded = run.status == RunStatus.succeeded
            user_id = run.user_id
            run_outcome = "interrupted" if run.status == RunStatus.interrupted else ("error" if run.status == RunStatus.failed else "ok")

        self._end_run_span(run_id, run_outcome)

        # Persistir eventos para consulta futura (correção do chat ao fazer F5)
        self._persist_events(run_id, buffer)
        # a execução pode ter criado/alterado comandos do agente (autocomplete do chat)
        from .services.agent_commands import invalidate as _invalidate_commands

        _invalidate_commands(system_id)

        if succeeded:
            # checkpoint da execução + publicação da app (ADR 0009, spec app-serving)
            from .services.systems import get_system

            fresh = get_system(system_id)
            if fresh is not None:
                from .models import User as UserM

                with session_scope() as s:
                    author = s.get(UserM, user_id)
                    if author is not None:
                        s.expunge(author)
                try:
                    checkpoints._record(fresh, run_id, run.summary or run.prompt[:80], author)
                except Exception:
                    log.exception("checkpoint falhou para %s", fresh.slug)
                # envio ao repositório remoto, quando o sistema tem um vínculo ativo (change
                # add-system-git-remote); falha de remoto nunca derruba a execução
                from . import git_sync

                git_sync.after_checkpoint(fresh, author)
                try:
                    from .edge import publish_app

                    publish_app(fresh)
                except OSError:
                    log.warning("não foi possível publicar rota para %s", fresh.slug)

    def _handle_gate_request(self, system_dict: dict, run_id: str, user_id: str, user_email: str, event: RunEvent, buffer: RunBuffer, session_id: str) -> None:
        """Pedido de permissão do harness: o portal classifica e decide (D2).

        bloqueada -> recusa automática; normal -> aprova automática; confirmável
        -> pendência aguardando o editor no chat (estado awaiting_approval).

        O harness (opencode) pede permissão para mais coisas do que comando de
        banco via bash — por exemplo acesso a diretório fora do workspace
        (`permission: "external_directory"`). Só "bash" passa pelo classificador
        de SQL (ADR 0017); qualquer outro tipo vira uma pendência genérica, sem
        fingir que é uma decisão de banco (`sql=None`: `decide_gate` não grava
        no histórico do gate de destrutivas por não ser uma decisão de SQL).
        """
        from . import gate

        request_id = event.meta.get("request_id", "")
        permission = event.meta.get("permission", "")
        system_id = system_dict["system_id"]

        if permission != "bash":
            self.pending_gates[run_id] = {
                "request_id": request_id,
                "session_id": session_id,
                "sql": None,
                "permission": permission,
                "detail": event.text or permission or "ação do agente",
                "connection_name": "",
                "reason": "",
                "system_id": system_id,
                "system_slug": system_dict["slug"],
                "agent_profile": system_dict.get("agent_profile"),
            }
            with session_scope() as s:
                run = s.get(AgentRun, run_id)
                if run is not None:
                    run.status = RunStatus.awaiting_approval
            buffer.push(event)
            return

        command = event.text
        sql = gate.extract_sql(command)

        if sql is None:
            classification, reason = gate.GateClass.CONFIRMABLE, "comando de banco sem SQL identificável"
        else:
            classification, reason = gate.classify_sql(sql)

        if classification is gate.GateClass.BLOCKED:
            self.harness_for(system_dict).reply_gate(system_dict, session_id, request_id, approve=False)
            gate.record_decision(system_id, sql or command, origin="agente",
                                 connection_name="", classification=classification,
                                 decision="bloqueada", run_id=run_id, author_id=user_id, author_email=user_email)
            _policy_decision_span(run_id, classification.value, "bloqueada")
            buffer.push(RunEvent("gate_denied", text=f"bloqueada pelo gate: {reason}", meta={"request_id": request_id}))
            return

        if classification is gate.GateClass.NORMAL:
            self.harness_for(system_dict).reply_gate(system_dict, session_id, request_id, approve=True)
            gate.record_decision(system_id, sql, origin="agente",
                                 connection_name="", classification=classification,
                                 decision="aprovada", run_id=run_id, author_id=user_id, author_email=user_email)
            _policy_decision_span(run_id, classification.value, "aprovada")
            buffer.push(RunEvent("gate_approved", text=f"liberada pelo gate: {sql[:80]}", meta={"request_id": request_id}))
            return

        # confirmável: pendência — editor decide no chat
        self.pending_gates[run_id] = {
            "request_id": request_id,
            "session_id": session_id,
            "sql": sql or command,
            "connection_name": "",
            "reason": reason,
            "system_id": system_id,
            "system_slug": system_dict["slug"],
            "agent_profile": system_dict.get("agent_profile"),
        }
        with session_scope() as s:
            run = s.get(AgentRun, run_id)
            if run is not None:
                run.status = RunStatus.awaiting_approval
        buffer.push(event)

    def _handle_question_asked(self, system_dict: dict, run_id: str, event: RunEvent, buffer: RunBuffer, session_id: str) -> None:
        """Pergunta que o próprio agente fez (ferramenta nativa `question` do
        opencode) — distinta do pedido de permissão (`gate_request`): aqui
        não há gate nenhum decidindo, o modelo decidiu perguntar por conta
        própria (achado ao vivo: pediu confirmação de um DELETE sem WHERE
        por iniciativa dele, não porque o portal pediu). Sem isto, a run
        ficava presa pra sempre — não existia como responder pela UI."""
        request_id = event.meta.get("request_id", "")
        self.pending_questions[run_id] = {
            "request_id": request_id,
            "session_id": session_id,
            "system_slug": system_dict["slug"],
            "agent_profile": system_dict.get("agent_profile"),
            "header": event.meta.get("header", ""),
            "question": event.text,
            "options": event.meta.get("options", []),
        }
        with session_scope() as s:
            run = s.get(AgentRun, run_id)
            if run is not None:
                run.status = RunStatus.awaiting_approval
        buffer.push(event)

    def decide_gate(self, run_id: str, request_id: str, approve: bool, user) -> bool:
        """Decisão do editor sobre um pedido confirmável (spec destructive-gate)."""
        from . import gate
        from .models import User as UserM

        info = self.pending_gates.get(run_id)
        if info is None or info["request_id"] != request_id:
            return False
        with session_scope() as s:
            author = s.get(UserM, user.id) if user is not None else None
            run_row = s.get(AgentRun, run_id)
            run_system_id = run_row.system_id if run_row is not None else None
            if author is not None:
                s.expunge(author)
        # A permissão é a de agora, lida do banco, e não a de quando a página foi montada
        # (pentest A-37): quem perdeu o acesso ao sistema, ou foi desativado, não decide.
        self._require_operator(author, run_system_id)
        # Tudo que a decisão grava acontece ANTES de liberar o harness: se o harness terminasse
        # a run enquanto ainda gravávamos (auditoria/span/evento), o worker gravava `succeeded`
        # e a volta para `running` vinha depois por cima — run "executando" para sempre (corrida
        # achada no E2E do gate). A volta para running é um UPDATE condicional e atômico.
        self.pending_gates.pop(run_id, None)
        _resume_run(run_id)
        # pendências sem SQL (permissão fora do domínio do gate, ex.: acesso a
        # diretório) não entram no histórico de decisões de banco — gravar ali
        # seria uma decisão de SQL inventada, sem statement nenhuma por trás
        if info["sql"] is not None:
            gate.record_decision(
                info["system_id"], info["sql"], origin="agente", connection_name=info["connection_name"],
                classification=gate.GateClass.CONFIRMABLE,
                decision="aprovada" if approve else "recusada", run_id=run_id,
                author_id=author.id if author else None, author_email=author.email if author else None,
            )
            _policy_decision_span(run_id, gate.GateClass.CONFIRMABLE.value, "aprovada" if approve else "recusada")
        buffer = self.buffers.get(run_id)
        if buffer:
            label = info["sql"][:80] if info["sql"] is not None else info.get("detail", "")
            buffer.push(RunEvent("gate_resolved", text=f"{'aprovada' if approve else 'recusada'} pelo editor: {label}"))
        harness_system = {"slug": info["system_slug"], "agent_profile": info.get("agent_profile")}
        try:
            self.harness_for(harness_system).reply_gate(harness_system, info["session_id"], request_id, approve)
        except Exception:
            # a decisão não chegou ao agente: a pendência volta, para o editor poder decidir de novo
            self.pending_gates[run_id] = info
            _pause_run(run_id)
            raise
        return True

    def decide_question(self, run_id: str, request_id: str, label: str) -> bool:
        """Resposta do editor a uma pergunta que o agente fez por conta
        própria — sem gate nenhum envolvido, não gera GateDecision (não é
        uma decisão sobre SQL, é só repassar a escolha pro opencode)."""
        info = self.pending_questions.get(run_id)
        if info is None or info["request_id"] != request_id:
            return False
        # mesma ordem de decide_gate: grava antes de liberar o harness (evita a corrida)
        self.pending_questions.pop(run_id, None)
        _resume_run(run_id)
        buffer = self.buffers.get(run_id)
        if buffer:
            buffer.push(RunEvent("question_resolved", text=f"respondida pelo editor: {label}"))
        harness_system = {"slug": info["system_slug"], "agent_profile": info.get("agent_profile")}
        try:
            self.harness_for(harness_system).reply_question(harness_system, info["session_id"], request_id, label)
        except Exception:
            self.pending_questions[run_id] = info
            _pause_run(run_id)
            raise
        return True

    @staticmethod
    def _require_operator(actor, system_id: str | None) -> None:
        """Quem decide um pedido do gate ou interrompe uma execução precisa, agora, poder
        conversar com o agente e acessar o sistema da execução."""
        from .rbac import NotPermitted, can_access_system, can_chat

        if (actor is None or system_id is None or not getattr(actor, "active", True)
                or not can_chat(actor) or not can_access_system(actor, system_id)):
            raise NotPermitted("você não tem acesso a esta execução")

    def interrupt(self, run_id: str, system: System, actor=None) -> None:
        if actor is not None:
            from .models import User as UserM

            with session_scope() as s:
                fresh = s.get(UserM, actor.id)
                run_row = s.get(AgentRun, run_id)
                run_system_id = run_row.system_id if run_row is not None else None
                if fresh is not None:
                    s.expunge(fresh)
            if run_system_id != system.id:
                run_system_id = None  # execução de outro sistema
            self._require_operator(fresh, run_system_id)
        harness_system = {"slug": system.slug, "agent_profile": system.agent_profile}
        harness = self.harness_for(system)
        # pedido pendente é recusado quando a run é interrompida
        pending = self.pending_gates.pop(run_id, None)
        if pending is not None:
            from . import gate

            harness.reply_gate(harness_system, pending["session_id"], pending["request_id"], approve=False)
            if pending["sql"] is not None:
                gate.record_decision(
                    system.id, pending["sql"], origin="agente", connection_name=pending["connection_name"],
                    classification=gate.GateClass.CONFIRMABLE, decision="recusada",
                    run_id=run_id, author_id=None,
                )
            buffer = self.buffers.get(run_id)
            if buffer:
                buffer.push(RunEvent("gate_resolved", text="recusada: execução interrompida"))
        pending_question = self.pending_questions.pop(run_id, None)
        if pending_question is not None:
            harness.reject_question(
                harness_system, pending_question["session_id"], pending_question["request_id"]
            )
            buffer = self.buffers.get(run_id)
            if buffer:
                buffer.push(RunEvent("question_resolved", text="rejeitada: execução interrompida"))
        with session_scope() as s:
            run = s.get(AgentRun, run_id)
            session_id = None
            if run is not None and run.chat_session_id:
                cs = s.get(ChatSession, run.chat_session_id)
                session_id = cs.harness_session_id if cs else None
        if session_id:
            harness.interrupt(harness_system, session_id)
        from . import broker

        broker.cancel_inference(run_id)

    def _persist_events(self, run_id: str, buffer: RunBuffer) -> None:
        """Salvar eventos do buffer no banco para recuperação após F5."""
        from .models import RunEventRecord

        events = buffer.snapshot()
        if not events:
            return
        with session_scope() as s:
            for event in events:
                record = RunEventRecord(
                    run_id=run_id,
                    kind=event.kind,
                    text=event.text,
                    meta=event.meta or {},
                )
                s.add(record)


_queue: AgentQueue | None = None


class UnknownHarnessProtocol(Exception):
    pass


def _harness_url(system: dict) -> str:
    from .agent_profiles import get_profile
    from .edge import system_container_name

    port = get_profile(system.get("agent_profile"))["harness_port"]
    return f"http://{system_container_name(system['slug'])}:{port}"


def _harness_auth(system: dict) -> dict[str, str]:
    """Token de serviço do sistema, exigido pela API do agente em toda chamada (change
    authenticate-agent-harness-api)."""
    from .harness_auth import auth_headers

    return auth_headers(system)


# Despacho de HarnessPort por `profile["harness_protocol"]` (change
# generalize-agent-runtime-plumbing) - cada fábrica constrói sua instância
# uma vez (AgentQueue a guarda em cache por protocolo, nunca por sistema:
# nenhuma implementação de harness guarda estado por sistema, ver
# harness_for). "claude-code-headless" (change add-claude-code-agent-profile,
# etapa 7) é o segundo protocolo registrado — critério de sucesso negativo
# do roadmap: zero mudança neste dispatch alem desta linha nova.
HARNESS_IMPLEMENTATIONS = {
    "opencode-http": lambda: OpencodeHarness(_harness_url, resolve_auth=_harness_auth),
    "claude-code-headless": lambda: ClaudeCodeHarness(_harness_url, resolve_auth=_harness_auth),
}


def get_queue() -> AgentQueue:
    global _queue
    if _queue is None:
        settings = get_settings()
        if settings.harness_mode == "fake":
            harness = FakeHarness(settings.workspaces_dir)
        else:
            harness = OpencodeHarness(_harness_url, resolve_auth=_harness_auth)
        _queue = AgentQueue(harness)
    return _queue
