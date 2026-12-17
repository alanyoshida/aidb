"""A limpeza do banco entre testes (`clean_db`, tests/conftest.py) não pode correr contra a
exportação em lote de spans de telemetria.

O `_PostgresSpanExporter` roda dentro de um `BatchSpanProcessor`, cuja thread exporta segundos
depois do fim do span. Se essa exportação cai entre o `DELETE` de `agent_telemetry_spans` e o de
`agent_runs`, a FK `agent_telemetry_spans_run_id_fkey` recusa o segundo e o setup do teste seguinte
quebra (visto no CI do PR #53, em `test_gate_queue.py`)."""

import threading

from sqlalchemy import event, func, select
from sqlalchemy.engine import Engine

from appaiforge import auth, telemetry
from appaiforge.db import session_scope
from appaiforge.models import AgentRun, AgentTelemetrySpan, UserType
from appaiforge.services.systems import create_system


def test_limpeza_nao_corre_contra_span_pendente_no_batch(clean_db, otel_span_exporter, reset_database):
    from opentelemetry import trace

    editor = auth.create_user("limpeza@t.local", "pw", UserType.editor.value)
    system = create_system(editor, "Limpeza", "limpeza-spans")
    with session_scope() as s:
        run = AgentRun(system_id=system.id, user_id=editor.id, prompt="qualquer")
        s.add(run)
        s.flush()
        run_id = run.id

    # Span encerrado e ainda na fila do BatchSpanProcessor (o atraso padrão é de 5 s).
    telemetry.start_child_span(run_id, "db.query").end()

    # Pior momento possível: a thread do batch exporta logo antes do DELETE de `agent_runs`,
    # com o de `agent_telemetry_spans` já feito na mesma transação.
    provider = trace.get_tracer_provider()

    def _export_now(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("DELETE FROM AGENT_RUNS"):
            worker = threading.Thread(target=provider.force_flush, name="otel-flush-simulado")
            worker.start()
            worker.join(10)

    event.listen(Engine, "before_cursor_execute", _export_now)
    try:
        reset_database()
    finally:
        event.remove(Engine, "before_cursor_execute", _export_now)

    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(AgentRun)) == 0
        assert s.scalar(select(func.count()).select_from(AgentTelemetrySpan)) == 0
