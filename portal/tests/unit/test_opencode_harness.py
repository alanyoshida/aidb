"""Unitários do OpencodeHarness: normalização contra servidor HTTP/SSE falso."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from appaiforge.harness.base import SessionExpiredError
from appaiforge.harness.opencode import OpencodeHarness, opencode_provider

SESSION = "ses_test123"


def _sse(events: list[dict]) -> bytes:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode()


@pytest.fixture()
def fake_opencode():
    """Servidor com endpoints mínimos do opencode serve."""
    state = {"events": [], "aborted": False, "replies": []}

    class Handler(BaseHTTPRequestHandler):
        def _json(self, payload, code=200):
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            if self.path == "/session":
                self._json({"id": SESSION})
            elif self.path == f"/session/{SESSION}/prompt_async":
                state.setdefault("prompts", []).append(json.loads(body or b"{}"))
                state.setdefault("order", []).append("prompt")
                self._json({"ok": True}, state.get("prompt_status", 200))
            elif self.path == f"/session/{SESSION}/command":
                state.setdefault("commands_sent", []).append(json.loads(body or b"{}"))
                self._json({"ok": True}, state.get("command_status", 200))
            elif self.path == f"/session/{SESSION}/abort":
                state["aborted"] = True
                self._json({"ok": True})
            elif "/permissions/" in self.path or ("/permission/" in self.path and self.path.endswith("/reply")):
                state.setdefault("replies", []).append((self.path, body.decode()))
                self._json({"ok": True})
            elif self.path.startswith("/question/") and self.path.endswith(("/reply", "/reject")):
                state.setdefault("question_replies", []).append((self.path, body.decode() if body else ""))
                self._json(True)
            else:
                self._json({"error": "not found"}, 404)

        def do_GET(self):
            if self.path == "/command":
                if state.get("commands_status", 200) != 200:
                    return self._json({"error": "x"}, state["commands_status"])
                return self._json(state.get("commands", []))
            if self.path == "/event":
                state.setdefault("order", []).append("event")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(_sse(state["events"]))
                return
            self._json({"error": "not found"}, 404)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state["base"] = f"http://127.0.0.1:{server.server_port}"
    state["server"] = server
    yield state
    server.shutdown()


def _evt(type_, **props):
    return {"id": "evt_x", "type": type_, "properties": props}


def _run(harness, system, prompt="faça"):
    out: list = []
    harness.run(system, SESSION, prompt, out.append)
    return out


def test_cria_sessao(fake_opencode):
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    assert harness.create_session({"slug": "erp"}).startswith("ses_")


def test_fluxo_completo_normaliza_eventos(fake_opencode):
    fake_opencode["events"] = [
        _evt("message.updated", sessionID=SESSION, info={"id": "msg_1", "role": "assistant", "model": {"providerID": "zhipuai", "modelID": "glm-4.6"}, "tokens": {"input": 100, "output": 50}}),
        _evt("message.part.updated", sessionID=SESSION, part={"type": "text", "text": "vou criar o arquivo", "messageID": "msg_1"}),
        _evt("message.part.updated", sessionID=SESSION, part={"type": "tool", "tool": "edit", "state": {"input": {"filePath": "/workspace/app/main.py"}, "output": "ok"}}),
        _evt("message.part.updated", sessionID=SESSION, part={"type": "tool", "tool": "bash", "state": {"input": {"command": "pytest"}, "output": "1 passed"}}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"})
    kinds = [e.kind for e in events]
    assert kinds[0] == "run_started"
    assert "usage" in kinds and "message" in kinds and "file_edited" in kinds and "command_run" in kinds
    assert kinds[-1] == "run_finished"
    usage = next(e for e in events if e.kind == "usage")
    assert usage.meta["input_tokens"] == 100 and usage.meta["model"] == "glm-4.6"
    edited = next(e for e in events if e.kind == "file_edited")
    assert edited.meta["file"].endswith("main.py")


def test_usage_em_formato_de_dict_nao_emite_evento(fake_opencode):
    """Contagem por provedor saiu do harness (D6): com o broker, o uso
    autoritativo vem do callback do LiteLLM; dicts aninhados do opencode
    não são mais desembrulhados aqui."""
    fake_opencode["events"] = [
        _evt("message.updated", sessionID=SESSION, info={"role": "assistant", "model": {"providerID": "zhipuai", "modelID": "glm-4.6"}, "tokens": {"input": {"tokens": 100}, "output": {"tokens": 50}}}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"})
    assert all(e.kind != "usage" for e in events)
    assert events[-1].kind == "run_finished"


def test_texto_da_mensagem_do_usuario_nao_vira_evento_de_mensagem(fake_opencode):
    """A pergunta do próprio editor também chega como `message.part.updated`
    (mesma `TextPart` do opencode, só que da mensagem `role: "user"`) — sem
    correlacionar `messageID` -> role, ela virava um RunEvent "message" igual
    ao de uma resposta do agente, e o chat a renderizava com o nome/avatar
    do agente (achado ao vivo: pergunta do editor aparecendo como se fosse
    resposta do agente)."""
    fake_opencode["events"] = [
        _evt("message.updated", sessionID=SESSION, info={"id": "msg_user", "role": "user"}),
        _evt("message.part.updated", sessionID=SESSION, part={"type": "text", "text": "quais as tabelas no banco ?", "messageID": "msg_user"}),
        _evt("message.updated", sessionID=SESSION, info={"id": "msg_assistant", "role": "assistant", "model": {"providerID": "zhipuai", "modelID": "glm-4.6"}}),
        _evt("message.part.updated", sessionID=SESSION, part={"type": "text", "text": "a tabela clientes", "messageID": "msg_assistant"}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"})
    messages = [e for e in events if e.kind == "message"]
    assert len(messages) == 1
    assert messages[0].text == "a tabela clientes"


def test_resposta_curta_sem_message_updated_ainda_aparece(fake_opencode):
    """Achado ao vivo: respostas rápidas/curtas (poucos tokens de saída) às
    vezes streamam a parte de texto ANTES do `message.updated` que diria o
    role (corrida real contra a latência do próprio opencode) — tratar
    "role ainda desconhecido" como "esconder" apagava a resposta de verdade
    do chat. Sem `message.updated` nenhum e com texto que não é o prompt
    enviado, a parte é tratada como resposta (único role possível no schema
    do opencode além de "user" é "assistant")."""
    fake_opencode["events"] = [
        _evt("message.part.updated", sessionID=SESSION, part={"type": "text", "text": "`public.clientes`", "messageID": "msg_rapida"}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"}, prompt="quais as tabelas do banco ?")
    messages = [e for e in events if e.kind == "message"]
    assert len(messages) == 1
    assert messages[0].text == "`public.clientes`"


def test_texto_igual_ao_prompt_sem_role_ainda_e_tratado_como_eco(fake_opencode):
    """Mesma corrida do teste acima, mas o texto da parte é idêntico ao
    prompt que acabou de ser enviado — critério de desempate: é o eco da
    própria mensagem do editor, não vira resposta do agente."""
    fake_opencode["events"] = [
        _evt("message.part.updated", sessionID=SESSION, part={"type": "text", "text": "quais as tabelas no banco ?", "messageID": "msg_user_rapido"}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"}, prompt="quais as tabelas no banco ?")
    assert all(e.kind != "message" for e in events)


def test_eventos_de_outra_sessao_sao_ignorados(fake_opencode):
    fake_opencode["events"] = [
        _evt("message.part.updated", sessionID="ses_outro", part={"type": "text", "text": "não é meu"}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"})
    assert [e.kind for e in events] == ["run_started", "run_finished"]


def test_abort_leva_a_run_interrupted(fake_opencode):
    fake_opencode["events"] = [
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    harness.interrupt({"slug": "erp"}, SESSION)
    events = _run(harness, {"slug": "erp"})
    assert events[-1].kind == "run_interrupted"
    assert fake_opencode["aborted"]


def test_prompt_so_e_enviado_depois_de_conectar_ao_stream(fake_opencode):
    """Uma recusa instantânea emite erro e "idle" em milissegundos: com o prompt disparado antes
    da conexão ao stream esses eventos se perdiam e a execução ficava "rodando" para sempre."""
    fake_opencode["events"] = [_evt("session.status", sessionID=SESSION, status={"type": "idle"})]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    _run(harness, {"slug": "erp"})
    assert fake_opencode["order"] == ["event", "prompt"]


def test_session_error_vira_run_error_com_a_primeira_linha(fake_opencode):
    """Formato real do opencode 1.19.5 para modelo fora do catálogo: dois session.error (o
    segundo com stack trace) e depois o idle, que não pode virar um run_finished mudo."""
    msg = ("Model not found: openrouter/z-ai/glm-5.3-flashx-legal. "
           "Did you mean: z-ai/glm-5.3-flashx, z-ai/glm-4.5-air, z-ai/glm-4.5v?")
    fake_opencode["events"] = [
        _evt("session.status", sessionID=SESSION, status={"type": "busy"}),
        _evt("session.error", sessionID=SESSION, error={"name": "UnknownError", "data": {"message": msg}}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
        _evt("session.error", sessionID=SESSION,
             error={"name": "UnknownError", "data": {"message": f"ProviderModelNotFoundError: {msg}\n    at x (y.js:1:2)"}}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"})
    assert [e.kind for e in events] == ["run_started", "run_error"]
    assert events[-1].text == msg


def test_session_error_sem_mensagem_usa_o_nome_do_erro(fake_opencode):
    fake_opencode["events"] = [_evt("session.error", sessionID=SESSION, error={"name": "ProviderAuthError"})]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"})
    assert events[-1].kind == "run_error" and events[-1].text == "ProviderAuthError"


def test_session_error_durante_interrupcao_vira_run_interrupted(fake_opencode):
    fake_opencode["events"] = [
        _evt("session.error", sessionID=SESSION, error={"name": "MessageAbortedError", "data": {"message": "aborted"}}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    harness.interrupt({"slug": "erp"}, SESSION)
    events = _run(harness, {"slug": "erp"})
    assert events[-1].kind == "run_interrupted"


def test_session_error_de_outra_sessao_e_ignorado(fake_opencode):
    fake_opencode["events"] = [
        _evt("session.error", sessionID="ses_outro", error={"name": "X", "data": {"message": "não é meu"}}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    assert [e.kind for e in _run(harness, {"slug": "erp"})] == ["run_started", "run_finished"]


def test_prompt_em_sessao_inexistente_continua_sessao_expirada(fake_opencode):
    fake_opencode["prompt_status"] = 404
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    with pytest.raises(SessionExpiredError):
        _run(harness, {"slug": "erp"})


def test_prompt_recusado_pelo_opencode_vira_run_error(fake_opencode):
    fake_opencode["prompt_status"] = 400
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"})
    assert events[-1].kind == "run_error" and "HTTP 400" in events[-1].text


def test_mapa_de_provedores():
    assert opencode_provider("glm") == ("zhipuai", "ZHIPU_API_KEY")
    assert opencode_provider("anthropic") == ("anthropic", "ANTHROPIC_API_KEY")


def test_usage_em_formato_int_do_provedor(fake_opencode):
    """GLM reporta tokens como inteiros ({input: 5}); o normalizador não pode quebrar."""
    fake_opencode["events"] = [
        _evt("message.updated", sessionID=SESSION, info={"role": "assistant", "model": {"providerID": "zhipuai", "modelID": "glm-4.6"}, "tokens": {"input": 120, "output": 80}}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"})
    usage = next(e for e in events if e.kind == "usage")
    assert usage.meta["input_tokens"] == 120
    assert usage.meta["output_tokens"] == 80
    assert events[-1].kind == "run_finished"


def test_partes_malformadas_nao_quebram_o_stream(fake_opencode):
    fake_opencode["events"] = [
        _evt("message.updated", sessionID=SESSION, info={"role": "assistant", "model": 0}),
        _evt("session.status", sessionID=SESSION, status=3),
        _evt("session.diff", sessionID=SESSION, diff="lixo"),
        _evt("message.part.updated", sessionID=SESSION, part={"type": "tool", "tool": "bash", "state": "erro"}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"})
    assert events[-1].kind == "run_finished"


def test_gate_request_normalizado_e_reply(fake_opencode):
    fake_opencode["events"] = [
        _evt("permission.asked", sessionID=SESSION, id="per_123", permission="bash",
             metadata={"command": 'psql "$URL" -c "DELETE FROM clientes"'}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    replies = []

    from http.server import BaseHTTPRequestHandler, HTTPServer as HS2

    class ReplyHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            replies.append((self.path, body.decode()))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    harness.reply_gate({"slug": "erp"}, SESSION, "per_123", approve=False)
    replies = fake_opencode["replies"]
    assert replies and f"/session/{SESSION}/permissions/per_123" in replies[0][0]
    assert '"reject"' in replies[0][1]

    events = _run(harness, {"slug": "erp"})
    gate_events = [e for e in events if e.kind == "gate_request"]
    assert len(gate_events) == 1
    assert gate_events[0].meta["request_id"] == "per_123"
    assert "DELETE FROM clientes" in gate_events[0].text


def test_question_asked_normalizado_e_reply_reject(fake_opencode):
    """A ferramenta nativa `question` do opencode (achado ao vivo: agente
    pediu confirmação de um DELETE sem WHERE por conta própria, sem gate
    nenhum envolvido) é distinta de permission.asked — tem request_id,
    header e opções próprios."""
    fake_opencode["events"] = [
        _evt("question.asked", sessionID=SESSION, id="que_123", tool={"messageID": "msg_1", "callID": "call_1"},
             questions=[{
                 "question": "Confirma apagar tudo?", "header": "Confirmar DELETE",
                 "options": [{"label": "Sim", "description": "apaga tudo"}, {"label": "Não", "description": "cancela"}],
             }]),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])

    events = _run(harness, {"slug": "erp"})
    question_events = [e for e in events if e.kind == "question_asked"]
    assert len(question_events) == 1
    assert question_events[0].meta["request_id"] == "que_123"
    assert question_events[0].meta["header"] == "Confirmar DELETE"
    assert question_events[0].meta["options"] == ["Sim", "Não"]
    assert question_events[0].text == "Confirma apagar tudo?"

    harness.reply_question({"slug": "erp"}, SESSION, "que_123", "Sim")
    harness.reject_question({"slug": "erp"}, SESSION, "que_999")
    replies = fake_opencode["question_replies"]
    assert replies[0][0] == "/question/que_123/reply"
    assert json.loads(replies[0][1]) == {"answers": [["Sim"]]}
    assert replies[1][0] == "/question/que_999/reject"


# --- comandos do agente (change add-openspec-to-system-container, tasks 4.2/4.3) ---

_COMMANDS = [
    {"name": "opsx-propose", "description": "Propose a new change", "source": "command",
     "template": "Propose a new change - create it.\n\n**Provided arguments**: $ARGUMENTS"},
    {"name": "opsx-apply", "description": "Implement tasks", "source": "command", "template": "Apply.\n$ARGUMENTS"},
    {"name": "openspec-propose", "description": "skill", "source": "skill", "template": "skill"},
]


def test_list_commands_so_comandos_com_nome_e_descricao(fake_opencode):
    fake_opencode["commands"] = _COMMANDS
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    assert harness.list_commands({"slug": "erp"}) == [
        {"name": "opsx-propose", "description": "Propose a new change"},
        {"name": "opsx-apply", "description": "Implement tasks"},
    ]


def test_list_commands_falha_vira_lista_vazia(fake_opencode):
    fake_opencode["commands_status"] = 500
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    assert harness.list_commands({"slug": "erp"}) == []
    assert OpencodeHarness(lambda sys_: "http://127.0.0.1:9").list_commands({"slug": "erp"}) == []


def test_comando_conhecido_vai_pelo_endpoint_de_comando(fake_opencode):
    fake_opencode["commands"] = _COMMANDS
    fake_opencode["events"] = [
        # eco do template expandido chegando antes do message.updated: não vira resposta
        _evt("message.part.updated", sessionID=SESSION,
             part={"type": "text", "text": "Propose a new change - create it.\n\n**Provided arguments**: filtro por data", "messageID": "msg_u"}),
        _evt("message.updated", sessionID=SESSION, info={"id": "msg_a", "role": "assistant"}),
        _evt("message.part.updated", sessionID=SESSION, part={"type": "text", "text": "change criada", "messageID": "msg_a"}),
        _evt("session.status", sessionID=SESSION, status={"type": "idle"}),
    ]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp", "provider": "glm", "model": "glm-4.6"}, prompt="/opsx-propose filtro por data")
    sent = fake_opencode["commands_sent"]
    from appaiforge.harness.opencode import COMMAND_PROJECT_HINT

    assert sent == [{"command": "opsx-propose", "arguments": f"filtro por data\n\n{COMMAND_PROJECT_HINT}",
                     "model": "zhipuai/glm-4.6"}]
    assert "/workspace" in COMMAND_PROJECT_HINT
    assert "prompts" not in fake_opencode
    messages = [e.text for e in events if e.kind == "message"]
    assert messages == ["change criada"]
    assert events[-1].kind == "run_finished"


def test_texto_comum_e_barra_desconhecida_seguem_pelo_prompt(fake_opencode):
    fake_opencode["commands"] = _COMMANDS
    fake_opencode["events"] = [_evt("session.status", sessionID=SESSION, status={"type": "idle"})]
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    _run(harness, {"slug": "erp"}, prompt="crie um CRUD")
    _run(harness, {"slug": "erp"}, prompt="/nao-existe x")
    assert [p["parts"][0]["text"] for p in fake_opencode["prompts"]] == ["crie um CRUD", "/nao-existe x"]
    assert "commands_sent" not in fake_opencode


def test_comando_recusado_pelo_agente_vira_run_error(fake_opencode):
    fake_opencode["commands"] = _COMMANDS
    fake_opencode["command_status"] = 500
    harness = OpencodeHarness(lambda sys_: fake_opencode["base"])
    events = _run(harness, {"slug": "erp"}, prompt="/opsx-apply minha-change")
    assert events[-1].kind == "run_error" and "/opsx-apply" in events[-1].text
