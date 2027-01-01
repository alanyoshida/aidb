"""Unitários do cliente do portal e do estado em memória do gateway (change
gateway-credencial-sob-demanda). Sem Docker: o estado usa um portal falso e relógio controlado; o
cliente fala com um servidor HTTP em loopback."""

import asyncio
import json
import time
from collections import Counter

import pytest
from cryptography.fernet import Fernet

from portal import PortalClient, PortalDenied, PortalUnavailable
from state import Credential, CredentialUnavailable, PortalState

SECRET = "sk-valor-de-teste-que-nunca-pode-vazar"


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=10))


# ---------- portal falso ----------

class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class FakePortal:
    """Responde como o portal: `secrets` é alias -> (revisão, valor, validade). `failing` faz as
    operações citadas falharem com a exceção; com `gate` definido, cada resposta espera por ele."""

    def __init__(self, **secrets):
        self.secrets = secrets or {"crm": ("r1", SECRET, None)}
        self.internet_enabled = True
        self.failing: dict[str, Exception] = {}
        self.gate: asyncio.Event | None = None
        self.count = Counter()
        self.known: list = []

    def config(self) -> dict:
        routes = [{"alias": alias, "secret_name": alias.upper(), "base_url": f"https://{alias}.example/{revision}",
                   "header_name": "Authorization", "header_prefix": "Bearer ", "max_rpm": 60,
                   "credential_revision": revision} for alias, (revision, _, _) in self.secrets.items()]
        config = {"internet_enabled": self.internet_enabled, "routes": routes}
        return {"revision": json.dumps(config), **config}

    async def call(self, op: str, payload: dict) -> dict:
        self.count[op] += 1
        if self.gate:
            await self.gate.wait()
        if op in self.failing:
            raise self.failing[op]
        if op == "config":
            self.known.append(payload["known"])
            config = self.config()
            return {"unchanged": True} if payload["known"] == config["revision"] else config
        if payload["alias"] not in self.secrets:
            return {"unavailable": True}
        revision, value, expires_in = self.secrets[payload["alias"]]
        return {"value": value, "revision": revision, "expires_in": expires_in}

    def down(self, *ops: str) -> None:
        self.failing = {op: PortalUnavailable("fora do ar") for op in ops or ("config", "credential")}


def make(**secrets) -> tuple[FakePortal, Clock, PortalState]:
    portal, clock = FakePortal(**secrets), Clock()
    return portal, clock, PortalState(portal, clock=clock)


async def use(state: PortalState, alias: str = "crm") -> str:
    """O que o gateway faz em cada chamada da app."""
    await state.refresh()
    return (await state.credential(alias)).value


async def settle() -> None:
    """Deixa as tarefas em segundo plano andarem até parar."""
    for _ in range(20):
        await asyncio.sleep(0)


# ---------- estado: configuração ----------

def test_primeira_chamada_busca_e_a_segunda_reaproveita():
    async def scenario():
        portal, _, state = make()
        assert [await use(state), await use(state)] == [SECRET, SECRET]
        assert portal.count == {"config": 1, "credential": 1}
        assert state.routes["crm"].base_url == "https://crm.example/r1"
        assert state.internet_enabled is True
    run(scenario())


def test_confere_de_novo_so_depois_de_5_segundos():
    async def scenario():
        portal, clock, state = make()
        await use(state)
        clock.now = 4.9
        await use(state)
        assert portal.count["config"] == 1
        clock.now = 5.1
        portal.internet_enabled = False
        await use(state)
        assert portal.count["config"] == 2
        assert state.internet_enabled is False
        assert portal.known[0] is None and portal.known[1]
    run(scenario())


def test_revogacao_some_com_a_rota_e_descarta_o_valor():
    async def scenario():
        portal, clock, state = make(crm=("r1", SECRET, None), erp=("e1", "outro", None))
        await use(state)
        kept = portal.secrets.pop("crm")
        clock.now = 6
        await state.refresh()
        assert list(state.routes) == ["erp"]
        with pytest.raises(CredentialUnavailable):
            await state.credential("crm")
        assert portal.count["credential"] == 1
        # liberada de novo com a mesma revisão: o valor antigo não ficou guardado
        portal.secrets["crm"] = kept
        clock.now = 12
        await use(state)
        assert portal.count["credential"] == 2
    run(scenario())


def test_portal_fora_segue_por_15_minutos_e_depois_recusa():
    async def scenario():
        portal, clock, state = make()
        await use(state)
        clock.now = 100
        await use(state)  # `unchanged` renova o prazo
        portal.down()
        clock.now = 100 + 899
        assert await use(state) == SECRET
        clock.now = 100 + 901
        with pytest.raises(CredentialUnavailable):
            await state.refresh()
    run(scenario())


def test_portal_fora_no_inicio_recusa_e_depois_atende():
    async def scenario():
        portal, clock, state = make()
        portal.down()
        with pytest.raises(CredentialUnavailable):
            await state.refresh()
        portal.failing = {}
        clock.now = 5.1
        assert await use(state) == SECRET
    run(scenario())


@pytest.mark.parametrize("op", ["config", "credential"])
def test_recusa_do_portal_bloqueia_na_hora(op):
    async def scenario():
        portal, clock, state = make()
        await use(state)
        portal.failing = {op: PortalDenied("recusado")}
        clock.now = 6
        if op == "credential":
            state.rejected("crm")  # força a busca do valor
        with pytest.raises(CredentialUnavailable):
            await use(state)
        assert state.routes == {} and state.internet_enabled is False
        # segue recusando mesmo dentro do intervalo em que não consulta
        with pytest.raises(CredentialUnavailable):
            await state.refresh()
        # aceito de novo: relê tudo, sem supor que ainda tem a configuração
        portal.failing = {}
        clock.now = 12
        assert await use(state) == SECRET
        assert portal.known[-1] is None
    run(scenario())


def test_configuracao_pedida_antes_da_recusa_nao_desfaz_o_bloqueio():
    async def scenario():
        portal, clock, state = make()
        await use(state)
        clock.now = 6
        portal.gate = config_gate = asyncio.Event()
        reading = asyncio.create_task(state.refresh())
        await settle()
        portal.gate, portal.failing = None, {"credential": PortalDenied("recusado")}
        state.rejected("crm")
        with pytest.raises(CredentialUnavailable):
            await state.credential("crm")
        portal.internet_enabled = False  # a resposta que chega traz a configuração inteira
        config_gate.set()
        with pytest.raises(CredentialUnavailable):
            await reading
        assert state.routes == {}
    run(scenario())


def test_portal_lento_nao_e_consultado_a_cada_chamada():
    async def scenario():
        portal, clock, state = make()
        portal.down()
        for now in (0, 1, 2, 3, 4):
            clock.now = now
            with pytest.raises(CredentialUnavailable):
                await state.refresh()
        assert portal.count["config"] == 1
    run(scenario())


# ---------- estado: credencial ----------

def test_valor_trocado_com_portal_fora_nao_usa_o_anterior():
    async def scenario():
        portal, clock, state = make()
        await use(state)
        portal.secrets["crm"] = ("r2", "valor-novo", None)
        portal.down("credential")
        clock.now = 6
        await state.refresh()
        with pytest.raises(CredentialUnavailable):
            await state.credential("crm")
        portal.failing = {}
        clock.now = 12
        assert await state.credential("crm") == Credential("valor-novo", "r2")
    run(scenario())


def test_credencial_vencida_nao_e_usada_nem_com_portal_fora():
    async def scenario():
        portal, clock, state = make(crm=("r1", SECRET, 100))
        await use(state)
        portal.down()
        clock.now = 99
        assert await use(state) == SECRET
        await settle()
        clock.now = 100
        with pytest.raises(CredentialUnavailable):
            await use(state)
    run(scenario())


def test_renova_em_segundo_plano_com_20_por_cento_restantes():
    async def scenario():
        portal, clock, state = make(crm=("r1", SECRET, 100))
        await use(state)
        clock.now = 79
        await use(state)
        await settle()
        assert portal.count["credential"] == 1
        clock.now = 81
        await state.refresh()
        portal.secrets["crm"] = ("r1", "renovado", 100)
        portal.gate = asyncio.Event()
        # com o portal preso, as chamadas seguem com o valor atual e um só pedido sai
        assert [(await state.credential("crm")).value for _ in range(3)] == [SECRET] * 3
        await settle()
        assert portal.count["credential"] == 2
        portal.gate.set()
        await settle()
        clock.now = 120  # o primeiro valor já teria vencido
        assert await use(state) == "renovado"
        assert portal.count["credential"] == 2
    run(scenario())


def test_renovacao_que_falha_nao_e_repetida_a_cada_chamada():
    async def scenario():
        portal, clock, state = make(crm=("r1", SECRET, 100))
        await use(state)
        portal.down("credential")
        for now, expected in ((81, 2), (82, 2), (85, 2), (87, 3)):
            clock.now = now
            assert await use(state) == SECRET
            await settle()
            assert portal.count["credential"] == expected
    run(scenario())


def test_validade_muito_curta_nao_vira_um_pedido_por_chamada():
    async def scenario():
        portal, clock, state = make(crm=("r1", SECRET, 5))
        await use(state)
        clock.now = 4.5  # já nos 20% finais
        assert await use(state) == SECRET
        await settle()
        assert portal.count["credential"] == 1
    run(scenario())


def test_cem_chamadas_sem_credencial_fazem_uma_busca_e_recusam_juntas():
    async def scenario():
        portal, _, state = make()
        await state.refresh()
        portal.down()
        portal.gate = asyncio.Event()
        calls = [asyncio.create_task(state.credential("crm")) for _ in range(100)]
        await settle()
        assert not any(c.done() for c in calls)
        portal.gate.set()
        results = await asyncio.gather(*calls, return_exceptions=True)
        assert {type(r) for r in results} == {CredentialUnavailable}
        assert portal.count["credential"] == 1
    run(scenario())


@pytest.mark.parametrize("failure", [PortalUnavailable("fora do ar"), RuntimeError("inesperado"), None])
def test_busca_que_falhou_so_e_repetida_depois_de_5_segundos(failure):
    async def scenario():
        portal, clock, state = make()
        await state.refresh()
        if failure:
            portal.failing = {"credential": failure}
        else:
            # a rota continua na configuração, mas a resposta vem sem valor
            config = portal.config()
            portal.config = lambda: config
            kept = portal.secrets.pop("crm")
        with pytest.raises(CredentialUnavailable):
            await state.credential("crm")
        asked = portal.count["credential"]
        for now in (0, 1, 4.9):
            clock.now = now
            with pytest.raises(CredentialUnavailable):
                await state.credential("crm")
        assert portal.count["credential"] == asked
        portal.failing = {}
        if not failure:
            portal.secrets["crm"] = kept
        clock.now = 5.1
        assert (await state.credential("crm")).value == SECRET
        assert portal.count["credential"] == asked + 1
    run(scenario())


def test_revisao_nova_da_rota_dispensa_a_espera_da_busca_que_falhou():
    async def scenario():
        portal, clock, state = make()
        await state.refresh()
        portal.down("credential")
        clock.now = 3
        with pytest.raises(CredentialUnavailable):
            await state.credential("crm")
        portal.failing = {}
        portal.secrets["crm"] = ("r2", "valor-novo", None)
        clock.now = 5.1  # 2,1 s depois da falha
        assert await use(state) == "valor-novo"
        assert portal.count["credential"] == 2
    run(scenario())


def test_revisao_que_muda_durante_a_busca_que_falha_tambem_dispensa_a_espera():
    async def scenario():
        portal, clock, state = make()
        await state.refresh()
        clock.now = 5.1
        portal.down("credential")
        portal.gate = gate = asyncio.Event()
        asking = asyncio.create_task(state.credential("crm"))
        await settle()
        portal.gate = None
        portal.secrets["crm"] = ("r2", "valor-novo", None)
        await state.refresh()
        gate.set()
        with pytest.raises(CredentialUnavailable):
            await asking
        portal.failing = {}
        assert (await state.credential("crm")).value == "valor-novo"
    run(scenario())


def test_401_logo_depois_de_renovacao_que_falhou_espera_5_segundos():
    async def scenario():
        portal, clock, state = make(crm=("r1", SECRET, 100))
        await use(state)
        portal.down("credential")
        clock.now = 81
        await use(state)
        await settle()
        assert portal.count["credential"] == 2
        for now, expected in ((82, 2), (85.9, 2), (86.1, 3), (88, 3)):
            clock.now = now
            state.rejected("crm")
            assert await use(state) == SECRET
            await settle()
            assert portal.count["credential"] == expected
    run(scenario())


def test_401_do_destino_busca_no_maximo_uma_vez_por_minuto():
    async def scenario():
        portal, clock, state = make(crm=("r1", SECRET, None), erp=("e1", "outro", None))
        await use(state)
        await use(state, "erp")
        portal.count.clear()
        portal.secrets["crm"] = ("r1", "renovado", None)
        state.rejected("crm")
        assert await use(state) == "renovado"  # a chamada seguinte já leva o valor novo
        assert portal.count["credential"] == 1
        for now in (1, 30, 59):
            clock.now = now
            state.rejected("crm")
            await use(state)
        assert portal.count["credential"] == 1
        state.rejected("erp")  # o limite é por alias
        await use(state, "erp")
        assert portal.count["credential"] == 2
        clock.now = 61
        state.rejected("crm")
        portal.down("credential")
        assert await use(state) == "renovado"  # a busca falhou: segue com o atual
        assert portal.count["credential"] == 3
        await use(state)
        assert portal.count["credential"] == 3
        state.rejected("nao-existe")
    run(scenario())


def test_alias_reaproveitado_nao_entrega_a_chave_nova_a_rota_antiga():
    async def scenario():
        portal, _, state = make()
        await state.refresh()
        portal.secrets["crm"] = ("r2", "chave-nova", None)  # outro segredo, outro destino
        credential = await state.credential("crm")
        # só entrega a chave nova depois de reler a rota que a cita
        assert credential == Credential("chave-nova", "r2")
        assert state.routes["crm"].credential_revision == "r2"
        assert state.routes["crm"].base_url == "https://crm.example/r2"
        assert portal.count == {"config": 2, "credential": 2}
    run(scenario())


def test_alias_reaproveitado_sem_reler_a_configuracao_recusa():
    async def scenario():
        portal, _, state = make()
        await use(state)
        portal.secrets["crm"] = ("r2", "chave-nova", None)
        portal.down("config")
        state.rejected("crm")
        # nem a chave nova no destino antigo, nem a anterior, que o portal já trocou
        for _ in range(2):
            with pytest.raises(CredentialUnavailable):
                await state.credential("crm")
    run(scenario())


def test_portal_sem_a_credencial_recusa_e_descarta_o_valor():
    async def scenario():
        portal, _, state = make()
        await use(state)
        del portal.secrets["crm"]
        state.rejected("crm")
        with pytest.raises(CredentialUnavailable):
            await state.credential("crm")
        assert state.routes == {}
    run(scenario())


def test_releitura_forcada_nao_aproveita_consulta_que_ja_estava_em_curso():
    async def scenario():
        portal, clock, state = make()
        await use(state)
        clock.now = 6
        portal.gate = asyncio.Event()
        ordinary = asyncio.create_task(state.refresh())
        await settle()
        forced = asyncio.create_task(state.refresh(force=True))
        await settle()
        assert portal.count["config"] == 2
        portal.gate.set()
        await asyncio.gather(ordinary, forced)
        assert portal.count["config"] == 3
    run(scenario())


def test_credencial_respeita_os_15_minutos_mesmo_sem_refresh():
    async def scenario():
        portal, clock, state = make()
        await use(state)
        clock.now = 899
        assert (await state.credential("crm")).value == SECRET
        clock.now = 901
        with pytest.raises(CredentialUnavailable):
            await state.credential("crm")
        assert portal.count["credential"] == 1  # nem busca: a configuração já não vale
    run(scenario())


def test_prazo_que_vence_durante_a_busca_tambem_recusa():
    async def scenario():
        portal, clock, state = make()
        await state.refresh()
        portal.gate = asyncio.Event()
        clock.now = 899
        asking = asyncio.create_task(state.credential("crm"))
        await settle()
        clock.now = 901
        portal.gate.set()
        with pytest.raises(CredentialUnavailable):
            await asking
    run(scenario())


def test_401_durante_uma_renovacao_que_falha_nao_se_perde():
    async def scenario():
        portal, clock, state = make(crm=("r1", SECRET, 100))
        await use(state)
        clock.now = 81
        await state.refresh()
        portal.down("credential")
        portal.gate = gate = asyncio.Event()
        await state.credential("crm")  # dispara a renovação em segundo plano
        await settle()
        state.rejected("crm")
        gate.set()
        await settle()
        assert portal.count["credential"] == 2
        portal.failing, portal.gate = {}, None
        portal.secrets["crm"] = ("r1", "renovado", 100)
        clock.now = 86.1
        # com o 401 lembrado, a chamada espera o valor novo em vez de sair com o recusado
        assert await use(state) == "renovado"
    run(scenario())


def test_401_durante_uma_renovacao_que_da_certo_nao_repete_a_busca():
    async def scenario():
        portal, clock, state = make(crm=("r1", SECRET, 100))
        await use(state)
        clock.now = 81
        await state.refresh()
        portal.secrets["crm"] = ("r1", "renovado", 100)
        portal.gate = asyncio.Event()
        await state.credential("crm")
        await settle()
        state.rejected("crm")  # é do valor anterior
        portal.gate.set()
        await settle()
        assert await use(state) == "renovado"
        assert portal.count["credential"] == 2
    run(scenario())


def test_credencial_que_chega_depois_de_a_rota_sumir_e_descartada():
    async def scenario():
        portal, clock, state = make()
        await state.refresh()
        portal.gate = gate = asyncio.Event()
        asking = asyncio.create_task(state.credential("crm"))
        await settle()
        kept, portal.gate = dict(portal.secrets), None
        portal.secrets.clear()
        clock.now = 6
        await state.refresh()
        assert state.routes == {}
        portal.secrets.update(kept)
        config = portal.config
        portal.config = lambda: {"revision": "vazia", "internet_enabled": True, "routes": []}
        gate.set()
        with pytest.raises(CredentialUnavailable):
            await asking
        # liberada de novo com a mesma revisão: a resposta atrasada não ficou guardada
        portal.config = config
        clock.now = 12
        asked = portal.count["credential"]
        assert await use(state) == SECRET
        assert portal.count["credential"] == asked + 1
    run(scenario())


def test_credencial_que_chega_depois_de_recusa_na_configuracao_e_descartada():
    async def scenario():
        portal, clock, state = make()
        await state.refresh()
        portal.gate = gate = asyncio.Event()
        asking = asyncio.create_task(state.credential("crm"))
        await settle()
        portal.gate, portal.failing = None, {"config": PortalDenied("recusado")}
        clock.now = 6
        with pytest.raises(CredentialUnavailable):
            await state.refresh()
        gate.set()
        with pytest.raises(CredentialUnavailable):
            await asking
        assert state.routes == {}
        portal.failing = {}
        clock.now = 12
        asked = portal.count["credential"]
        assert await use(state) == SECRET
        assert portal.count["credential"] == asked + 1
    run(scenario())


# ---------- estado: concorrência ----------

def test_cem_chamadas_simultaneas_fazem_uma_consulta():
    async def scenario():
        portal, _, state = make()
        portal.gate = asyncio.Event()
        calls = [asyncio.create_task(use(state)) for _ in range(100)]
        await settle()
        assert portal.count == {"config": 1}
        portal.gate.set()
        assert await asyncio.gather(*calls) == [SECRET] * 100
        assert portal.count == {"config": 1, "credential": 1}
    run(scenario())


@pytest.mark.parametrize("op", ["config", "credential"])
def test_cancelar_quem_consulta_nao_afeta_quem_espera(op):
    async def scenario():
        portal, _, state = make()
        if op == "credential":
            await state.refresh()
        portal.gate = asyncio.Event()
        first = asyncio.create_task(use(state))
        await settle()
        others = [asyncio.create_task(use(state)) for _ in range(3)]
        await settle()
        first.cancel()
        await settle()
        assert first.cancelled() and not any(t.done() for t in others)
        portal.gate.set()
        assert await asyncio.gather(*others) == [SECRET] * 3
        assert portal.count == {"config": 1, "credential": 1}
    run(scenario())


def test_encerrar_cancela_o_segundo_plano_e_solta_quem_espera():
    async def scenario():
        portal, _, state = make()
        unhandled = []
        asyncio.get_running_loop().set_exception_handler(lambda _, context: unhandled.append(context))
        portal.gate = asyncio.Event()
        waiting = asyncio.create_task(use(state))
        await settle()
        await state.aclose()
        with pytest.raises(CredentialUnavailable):
            await waiting
        assert asyncio.all_tasks() == {asyncio.current_task()}
        assert unhandled == []
    run(scenario())


@pytest.mark.parametrize("waiting_for", ["config", "forced", "rejected"])
def test_encerrado_nao_cria_tarefa_e_recusa_quem_esperava(waiting_for):
    async def scenario():
        portal, clock, state = make()
        await use(state)  # há configuração e valor em memória, e mesmo assim recusa
        clock.now = 6
        if waiting_for == "rejected":
            await state.refresh()
            state.rejected("crm")
        portal.gate = asyncio.Event()
        calls = [asyncio.create_task(state.credential("crm") if waiting_for == "rejected" else state.refresh())]
        await settle()
        if waiting_for == "forced":
            # espera a consulta em curso para então fazer a sua
            calls.append(asyncio.create_task(state.refresh(force=True)))
            await settle()
        asked = portal.count.copy()
        await state.aclose()
        results = await asyncio.gather(*calls, return_exceptions=True)
        assert {type(r) for r in results} == {CredentialUnavailable}
        clock.now = 20
        for late in (state.refresh, lambda: state.refresh(force=True), lambda: state.credential("crm")):
            with pytest.raises(CredentialUnavailable):
                await late()
        assert portal.count == asked
        assert asyncio.all_tasks() == {asyncio.current_task()}
    run(scenario())


def test_erro_inesperado_vira_recusa_sem_expor_o_conteudo():
    async def scenario():
        logs = []
        portal = FakePortal()
        state = PortalState(portal, clock=Clock(), log=lambda *a: logs.append(" ".join(map(str, a))))
        portal.failing = {"config": RuntimeError(SECRET)}
        with pytest.raises(CredentialUnavailable) as error:
            await state.refresh()
        await settle()
        assert "RuntimeError" in "".join(logs)
        assert SECRET not in "".join(logs) + repr(error.value)
    run(scenario())


def test_repr_da_credencial_nao_mostra_o_valor():
    async def scenario():
        _, _, state = make()
        await state.refresh()
        credential = await state.credential("crm")
        assert credential.value == SECRET
        assert SECRET not in repr(credential) + str(credential) + repr(vars(state))
    run(scenario())


@pytest.mark.parametrize("sent, internal", [
    ({"internal": True}, True), ({"internal": False}, False), ({}, False),
    ({"internal": None}, False), ({"internal": "true"}, False), ({"internal": 1}, False),
])
def test_marca_interna_da_rota_so_vale_se_for_verdadeira(sent, internal):
    async def scenario():
        portal, _, state = make()
        config = portal.config()
        config["routes"][0].update(sent)
        portal.config = lambda: config
        await use(state)  # a falta do campo não derruba a consulta
        assert state.routes["crm"].internal is internal
    run(scenario())


# ---------- cliente do portal ----------

KEY = Fernet.generate_key().decode()
CREDENTIAL = {"value": SECRET, "revision": "r1", "expires_in": None}


def seal(payload, key: str = KEY) -> bytes:
    return Fernet(key).encrypt(json.dumps(payload).encode())


class PortalServer:
    """Servidor HTTP em loopback. `answer(pedido aberto, corpo selado)` devolve (status, corpo) ou
    (status, corpo, cabeçalhos extras)."""

    def __init__(self, answer, key: str = KEY):
        self.answer = answer
        self.key = key
        self.requests: list[tuple[str, dict, dict]] = []
        self.traffic = b""

    async def handle(self, reader, writer):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode().split("\r\n")
            headers = {n.lower(): v.strip() for n, _, v in (line.partition(":") for line in lines[1:] if line)}
            body = await reader.readexactly(int(headers["content-length"]))
            request = json.loads(Fernet(self.key).decrypt(body, ttl=60))
            self.requests.append((lines[0], headers, request))
            status, content, *extra = self.answer(request, body)
            response = (f"HTTP/1.1 {status} X\r\ncontent-length: {len(content)}\r\nconnection: close\r\n"
                        f"{''.join(extra)}\r\n").encode() + content
            self.traffic += head + body + response
            writer.write(response)
            await writer.drain()
        finally:
            writer.close()

    async def __aenter__(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}"
        self.client = PortalClient(self.url + "/", "sistema-1", self.key)
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()
        self.server.close()


def reply_with(payload: dict, key: str = KEY):
    return lambda request, _: (200, seal({**payload, "nonce": request["nonce"], "reply": request["op"]}, key))


def test_trafego_nao_contem_chave_nem_valor():
    async def scenario():
        async with PortalServer(reply_with(CREDENTIAL)) as server:
            for _ in range(2):
                reply = await server.client.call("credential", {"alias": "crm"})
                assert reply["value"] == SECRET
            line, headers, request = server.requests[0]
            assert line == "POST /internal/api-gateway/v1/credential HTTP/1.1"
            assert headers["x-aidb-apigw-system"] == "sistema-1"
            assert (request["op"], request["alias"]) == ("credential", "crm")
            assert request["nonce"] != server.requests[1][2]["nonce"]
            assert KEY.encode() not in server.traffic and SECRET.encode() not in server.traffic
    run(scenario())


def test_resposta_repetida_e_recusada():
    async def scenario():
        recorded = []

        def answer(request, body):
            recorded.append(reply_with(CREDENTIAL)(request, body))
            return recorded[0]

        async with PortalServer(answer) as server:
            await server.client.call("credential", {"alias": "crm"})
            with pytest.raises(PortalUnavailable):
                await server.client.call("credential", {"alias": "crm"})
    run(scenario())


def test_pedido_refletido_nao_passa_por_resposta():
    async def scenario():
        async with PortalServer(lambda _, body: (200, body)) as server:
            with pytest.raises(PortalUnavailable):
                # o pedido traz até os campos de uma resposta válida: só falta o `reply`
                await server.client.call("credential", {"alias": "crm", **CREDENTIAL})
    run(scenario())


def test_401_e_5xx_viram_erros_distintos():
    async def scenario():
        for status, expected in ((401, PortalDenied), (400, PortalUnavailable), (413, PortalUnavailable),
                                 (500, PortalUnavailable), (503, PortalUnavailable)):
            async with PortalServer(lambda *_, s=status: (s, b"{}")) as server:
                with pytest.raises(expected):
                    await server.client.call("config", {"known": None})
    run(scenario())


def test_nao_segue_redirecionamento_nem_usa_proxy_do_ambiente(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")

    async def scenario():
        async with PortalServer(reply_with({"recorded": 1})) as other:
            assert await other.client.call("calls", {"calls": []})
            other.requests.clear()
            async with PortalServer(lambda *_: (307, b"", f"location: {other.url}/x\r\n")) as server:
                with pytest.raises(PortalUnavailable):
                    await server.client.call("calls", {"calls": []})
                assert len(server.requests) == 1
            assert other.requests == []
    run(scenario())


def test_portal_inalcancavel_ou_que_goteia_estoura_o_limite():
    async def scenario():
        async def drip(reader, writer):
            try:
                writer.write(b"HTTP/1.1 200 OK\r\ncontent-length: 1000\r\n\r\n")
                while True:
                    writer.write(b"x")
                    await writer.drain()
                    await asyncio.sleep(0.02)
            except ConnectionError:
                pass
            finally:
                writer.close()

        server = await asyncio.start_server(drip, "127.0.0.1", 0)
        url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        client = PortalClient(url, "sistema-1", KEY, timeout=0.2)
        started = time.monotonic()
        with pytest.raises(PortalUnavailable):
            await client.call("config", {"known": None})
        assert time.monotonic() - started < 2
        server.close()
        await asyncio.sleep(0.05)
        with pytest.raises(PortalUnavailable):
            await client.call("config", {"known": None})
        await client.aclose()
        with pytest.raises(PortalUnavailable):  # cliente já encerrado
            await client.call("config", {"known": None})
    run(scenario())


ROUTE = {"alias": "crm", "secret_name": "CRM", "base_url": "https://crm.example", "header_name": "Authorization",
         "header_prefix": "Bearer ", "max_rpm": 60, "credential_revision": "r1"}
CONFIG = {"revision": "c1", "internet_enabled": True, "routes": [ROUTE]}


def without(data: dict, name: str) -> dict:
    return {k: v for k, v in data.items() if k != name}


@pytest.mark.parametrize("op, payload", [
    ("config", CONFIG), ("config", {**CONFIG, "routes": [{**ROUTE, "internal": True}]}),
    ("config", {**CONFIG, "routes": []}), ("config", {"unchanged": True}),
    ("credential", CREDENTIAL), ("credential", {**CREDENTIAL, "expires_in": 3600.5}),
    ("credential", {"unavailable": True}), ("calls", {"recorded": 0}),
])
def test_respostas_do_contrato_sao_aceitas(op, payload):
    async def scenario():
        async with PortalServer(reply_with(payload)) as server:
            reply = await server.client.call(op, {})
            assert {k: reply[k] for k in payload} == payload
    run(scenario())


@pytest.mark.parametrize("op, payload", [
    *[("config", without(CONFIG, name)) for name in CONFIG],
    *[("config", {**CONFIG, "routes": [without(ROUTE, name)]}) for name in ROUTE],
    ("config", {**CONFIG, "routes": [{**ROUTE, "max_rpm": "60"}]}),
    ("config", {**CONFIG, "routes": [{**ROUTE, "max_rpm": True}]}),
    ("config", {**CONFIG, "routes": ["crm"]}), ("config", {**CONFIG, "routes": None}),
    ("config", {**CONFIG, "internet_enabled": "false"}), ("config", {"unchanged": False}),
    *[("credential", without(CREDENTIAL, name)) for name in CREDENTIAL],
    ("credential", {**CREDENTIAL, "value": None}), ("credential", {**CREDENTIAL, "revision": 1}),
    *[("credential", {**CREDENTIAL, "expires_in": bad})
      for bad in ("60", True, 0, -1, float("nan"), float("inf"), 10**400)],
    ("calls", {}), ("calls", {"recorded": "1"}),
])
def test_resposta_malformada_vira_portal_indisponivel(op, payload):
    async def scenario():
        async with PortalServer(reply_with(payload)) as server:
            with pytest.raises(PortalUnavailable) as error:
                await server.client.call(op, {})
            assert SECRET not in str(error.value)
    run(scenario())


@pytest.mark.parametrize("body", [
    b"", b"{}", seal(CREDENTIAL, Fernet.generate_key().decode()), Fernet(KEY).encrypt(SECRET.encode()),
    Fernet(KEY).encrypt(b"\xff"), Fernet(KEY).encrypt(b"[" * 200_000), seal([SECRET]), seal(None),
], ids=range(8))
def test_corpo_que_nao_abre_nao_expoe_o_conteudo(body):
    async def scenario():
        async with PortalServer(lambda *_: (200, body)) as server:
            with pytest.raises(PortalUnavailable) as error:
                await server.client.call("credential", {"alias": "crm"})
            # nem encadeada: JSONDecodeError guarda o texto aberto em `doc`
            assert error.value.__context__ is None and error.value.__cause__ is None
            assert SECRET not in str(error.value) and KEY not in str(error.value)
    run(scenario())
