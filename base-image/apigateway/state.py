"""Configuração e credenciais do gateway de saída, só em memória (change
gateway-credencial-sob-demanda, D4 a D6).

O portal é consultado apenas quando há chamada da app. Cada consulta roda numa tarefa própria, que as
chamadas simultâneas esperam juntas: cancelar uma delas (a app desconectou) não interrompe a consulta
nem as outras. As tarefas não devolvem erro a quem espera: atualizam o estado, e cada chamada decide
pelo que ficou nele.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field

from portal import PortalDenied, PortalUnavailable

CHECK_INTERVAL = 5.0
OFFLINE_TOLERANCE = 15 * 60.0
REJECTED_INTERVAL = 60.0
RENEW_FRACTION = 0.2


class CredentialUnavailable(Exception):
    """Não há configuração ou credencial que possa ser usada agora."""


@dataclass(frozen=True)
class RouteConfig:
    alias: str
    secret_name: str
    base_url: str
    header_name: str
    header_prefix: str
    max_rpm: int
    credential_revision: str
    internal: bool = False  # só o portal marca; sem a marca, o destino segue a regra comum


@dataclass(frozen=True)
class Credential:
    value: str = field(repr=False)
    revision: str


class _Entry:
    """O que se sabe da credencial de um alias."""

    def __init__(self) -> None:
        self.credential: Credential | None = None
        self.expires_at: float | None = None
        self.renew_at: float | None = None
        self.asked_at = 0.0  # início da última busca
        self.asked_revision = ""  # revisão que a rota citava nessa busca
        self.failed = False  # essa busca não trouxe valor que sirva
        self.rejected = False  # o destino respondeu 401 a este valor
        self.rejected_fetch_at: float | None = None  # última busca feita por causa de um 401
        self.fetching: asyncio.Task | None = None


def _running(task: asyncio.Task | None) -> bool:
    return task is not None and not task.done()


class PortalState:
    def __init__(self, portal, *, clock: Callable[[], float] = time.monotonic,
                 log: Callable[..., None] = lambda *a: None):
        self.routes: dict[str, RouteConfig] = {}
        self.internet_enabled = False
        self._portal = portal
        self._clock = clock
        self._log = log
        self._entries: dict[str, _Entry] = {}
        self._revision: str | None = None
        self._attempted_at: float | None = None
        self._confirmed_at: float | None = None
        self._denials = 0
        self._closed = False
        self._consulting: asyncio.Task | None = None
        self._tasks: set[asyncio.Task] = set()  # o laço de eventos só guarda referência fraca

    async def aclose(self) -> None:
        """Cancela as consultas em curso. Quem as espera, e quem chamar depois, recebe
        `CredentialUnavailable`, e nenhuma outra consulta começa."""
        self._closed = True
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # -- configuração --------------------------------------------------------------------------

    async def refresh(self, *, force: bool = False) -> None:
        """Confere a configuração se a última tentativa passou do intervalo (ou sempre, com `force`)."""
        if force and _running(self._consulting):
            # a consulta em curso pode ter saído antes da mudança que se quer enxergar
            await asyncio.wait({self._consulting})
        if not self._closed and not _running(self._consulting) and (force or self._check_due()):
            self._consulting = self._spawn(self._consult())
        if _running(self._consulting):
            await asyncio.wait({self._consulting})
        self._require_config()

    def _require_config(self) -> None:
        """Recusa se não há configuração confirmada dentro do prazo, ou se o estado foi encerrado."""
        if (self._closed or self._confirmed_at is None
                or self._clock() - self._confirmed_at > OFFLINE_TOLERANCE):
            raise CredentialUnavailable("sem configuração do portal")

    def _check_due(self) -> bool:
        return self._attempted_at is None or self._clock() - self._attempted_at > CHECK_INTERVAL

    async def _consult(self) -> None:
        self._attempted_at = started = self._clock()
        denials = self._denials
        try:
            reply = await self._portal.call("config", {"known": self._revision})
        except PortalDenied:
            self._deny()
            return
        except PortalUnavailable as exc:
            self._log("configuração não conferida no portal:", exc)
            return
        if denials != self._denials:
            return  # o portal recusou o gateway enquanto esta resposta vinha
        if not reply.get("unchanged"):
            self._apply(reply)
        elif self._revision is None:
            return  # nada em memória para continuar valendo
        self._confirmed_at = started

    def _apply(self, reply: dict) -> None:
        names = RouteConfig.__dataclass_fields__.keys() - {"internal"}
        self.routes = {r["alias"]: RouteConfig(**{name: r[name] for name in names}, internal=r.get("internal") is True)
                       for r in reply["routes"]}
        self.internet_enabled = reply["internet_enabled"]
        self._revision = reply["revision"]
        self._entries = {alias: self._entries.get(alias) or _Entry() for alias in self.routes}

    def _deny(self) -> None:
        """Recusa não é queda (D6): nada do que está em memória pode continuar em uso."""
        self._log("o portal recusou este gateway")
        self._denials += 1
        self.routes = {}
        self.internet_enabled = False
        self._entries = {}
        self._revision = None
        self._confirmed_at = None

    # -- credencial ----------------------------------------------------------------------------

    async def credential(self, alias: str) -> Credential:
        """Credencial da revisão citada pela rota em `self.routes` no momento do retorno.

        A busca pode reler a configuração. Quem guardou a rota antes de chamar deve lê-la de novo,
        para não mandar a chave nova ao destino antigo (D5).
        """
        self._require_config()
        entry = self._entries.get(alias)
        if entry is None:
            raise CredentialUnavailable("API externa não disponível neste sistema")
        if not self._usable(alias, entry) or entry.rejected:
            if fetching := self._fetch_task(alias, entry):
                await asyncio.wait({fetching})
        elif self._renewal_due(entry):
            self._fetch_task(alias, entry)
        self._require_config()  # a espera pode ter passado do prazo ou do encerramento
        if not self._usable(alias, entry):
            raise CredentialUnavailable("credencial não obtida do portal")
        return entry.credential

    def rejected(self, alias: str) -> None:
        """O destino respondeu 401: a próxima chamada busca o valor de novo, com limite por alias."""
        entry = self._entries.get(alias)
        if entry is None:
            return
        last = entry.rejected_fetch_at
        if last is None or self._clock() - last >= REJECTED_INTERVAL:
            entry.rejected = True

    def _usable(self, alias: str, entry: _Entry) -> bool:
        route = self.routes.get(alias)
        return (route is not None and entry.credential is not None
                and entry.credential.revision == route.credential_revision
                and (entry.expires_at is None or self._clock() < entry.expires_at))

    def _renewal_due(self, entry: _Entry) -> bool:
        now = self._clock()
        # o segundo limite evita um pedido por chamada se o portal devolver validades muito curtas
        return entry.renew_at is not None and now >= entry.renew_at and now - entry.asked_at > CHECK_INTERVAL

    def _fetch_task(self, alias: str, entry: _Entry) -> asyncio.Task | None:
        """Busca em curso do alias, ou uma nova; None se a última falhou há pouco."""
        if not _running(entry.fetching):
            if self._must_wait(alias, entry):
                return None
            entry.fetching = self._spawn(self._fetch(alias, entry))
        return entry.fetching

    def _must_wait(self, alias: str, entry: _Entry) -> bool:
        """Depois de uma falha, outra busca só passado o intervalo, ou já se a rota mudou de revisão."""
        return (entry.failed and self._clock() - entry.asked_at <= CHECK_INTERVAL
                and self.routes[alias].credential_revision == entry.asked_revision)

    async def _fetch(self, alias: str, entry: _Entry) -> None:
        before, answers_rejection = entry.credential, entry.rejected
        if answers_rejection:
            entry.rejected_fetch_at = self._clock()
        try:
            if not await self._fetch_once(alias, entry):
                # a rota em memória está velha: relê antes de aceitar a credencial
                await self.refresh(force=True)
                await self._fetch_once(alias, entry)
        except PortalDenied:
            self._deny()
        except PortalUnavailable as exc:
            self._log(f"credencial de {alias} não obtida do portal:", exc)
        except CredentialUnavailable:
            pass  # a releitura não deixou configuração em uso; `_consult` já registrou o motivo
        finally:
            # um 401 que chegou durante uma busca que falhou ainda é do valor em uso: fica para a próxima
            if answers_rejection or entry.credential is not before:
                entry.rejected = False

    async def _fetch_once(self, alias: str, entry: _Entry) -> bool:
        """Busca e guarda. False se o que o portal tem não é o que a rota em memória cita; nesse caso
        o valor anterior também é descartado, pois pode ter sido trocado por vazamento."""
        route = self.routes.get(alias)
        if route is None:
            return False  # a rota sumiu enquanto a busca começava ou relia a configuração
        # a validade conta do pedido, e não da resposta: erra para o lado de vencer antes
        entry.asked_at = started = self._clock()
        entry.asked_revision = route.credential_revision
        entry.failed = True  # até chegar um valor que sirva
        reply = await self._portal.call("credential", {"alias": alias})
        route = self.routes.get(alias)
        if route is None or reply.get("unavailable") or reply["revision"] != route.credential_revision:
            entry.credential = None
            return False
        expires_in = reply["expires_in"]
        entry.failed = False
        entry.credential = Credential(reply["value"], reply["revision"])
        entry.expires_at = None if expires_in is None else started + expires_in
        entry.renew_at = None if expires_in is None else started + expires_in * (1 - RENEW_FRACTION)
        return True

    # -- tarefas -------------------------------------------------------------------------------

    def _spawn(self, work: Coroutine) -> asyncio.Task:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._finished)
        return task

    def _finished(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            # só o tipo: a mensagem poderia trazer conteúdo da resposta
            self._log("erro inesperado na consulta ao portal:", type(task.exception()).__name__)
