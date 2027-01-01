"""Unitários do entrypoint do sidecar (task 5.1) — sem rede real."""

import asyncio

import pytest
import proxy
import sidecar


def test_allow_list_from_env_parseia_pares_host_porta(monkeypatch):
    monkeypatch.setenv("ALLOWED_HOSTS", '[["openrouter.ai", 443], ["pypi.org", 443]]')
    allow = sidecar.allow_list_from_env()
    assert allow.permits("openrouter.ai", 443)
    assert allow.permits("pypi.org", 443)
    assert not allow.permits("example.com", 443)


def test_allow_list_from_env_vazia_por_default(monkeypatch):
    monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
    allow = sidecar.allow_list_from_env()
    assert not allow.permits("qualquer.com", 443)


def test_port_from_env_usa_default_15500(monkeypatch):
    monkeypatch.delenv("LISTEN_PORT", raising=False)
    assert sidecar.port_from_env() == 15500


def test_port_from_env_le_a_env(monkeypatch):
    monkeypatch.setenv("LISTEN_PORT", "19999")
    assert sidecar.port_from_env() == 19999


# ---------- lista em arquivo, relida com o proxy no ar (change proxy-sem-recriar-pod) ----------

def test_arquivo_ausente_nao_libera_nada_e_passa_a_valer_quando_aparece(tmp_path):
    arquivo = tmp_path / "allowed"
    fonte = sidecar.AllowListFile(str(arquivo))
    fonte.reload()
    assert not fonte.live.permits("pypi.org", 443)
    arquivo.write_text('[["pypi.org", 443]]')
    fonte.reload()
    assert fonte.live.permits("pypi.org", 443)


@pytest.mark.parametrize("ruim", ["", "{", "[1]", '{"a": 1}', '[["pypi.org"]]', "null", '[[1, 443]]'])
def test_arquivo_invalido_ou_sumido_mantem_a_ultima_lista(tmp_path, capsys, ruim):
    arquivo = tmp_path / "allowed"
    arquivo.write_text('[["pypi.org", 443]]')
    fonte = sidecar.AllowListFile(str(arquivo))
    fonte.reload()
    arquivo.write_text(ruim)
    fonte.reload()
    fonte.reload()
    assert fonte.live.permits("pypi.org", 443)
    assert capsys.readouterr().out.count("ilegível") == 1
    arquivo.unlink()
    fonte.reload()
    assert fonte.live.permits("pypi.org", 443)
    arquivo.write_text("[]")
    fonte.reload()
    assert not fonte.live.permits("pypi.org", 443)


def test_tirar_o_destino_corta_o_tunel_aberto_e_so_ele(tmp_path, monkeypatch):
    """Proxy de verdade em loopback: dois túneis abertos, um destino sai do arquivo."""
    monkeypatch.setattr(sidecar, "RELOAD_SECONDS", 0.05)
    arquivo = tmp_path / "allowed"

    async def porta_livre() -> int:
        servidor = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
        porta = servidor.sockets[0].getsockname()[1]
        servidor.close()
        await servidor.wait_closed()
        return porta

    async def eco(reader, writer):
        while dados := await reader.read(100):
            writer.write(dados)
            await writer.drain()
        writer.close()

    async def abrir(proxy: int, destino: int):
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy)
        writer.write(f"CONNECT localhost:{destino} HTTP/1.1\r\n\r\n".encode())
        linha = await asyncio.wait_for(reader.readline(), 5)
        await reader.readline()
        return reader, writer, linha

    async def cenario():
        ecos = [await asyncio.start_server(eco, "127.0.0.1", 0) for _ in range(2)]
        fica, sai = (s.sockets[0].getsockname()[1] for s in ecos)
        arquivo.write_text(f'[["localhost", {fica}], ["localhost", {sai}]]')
        proxy = await porta_livre()
        monkeypatch.setenv("LISTEN_PORT", str(proxy))
        monkeypatch.setenv("ALLOWED_HOSTS_FILE", str(arquivo))
        processo = asyncio.create_task(sidecar.run())
        await asyncio.sleep(0.2)
        r1, w1, l1 = await abrir(proxy, fica)
        r2, w2, l2 = await abrir(proxy, sai)
        assert b"200" in l1 and b"200" in l2

        arquivo.write_text(f'[["localhost", {fica}]]')
        try:
            assert await asyncio.wait_for(r2.read(), 5) == b""  # cortado
        except ConnectionResetError:
            pass
        w1.write(b"oi")
        assert await asyncio.wait_for(r1.readexactly(2), 5) == b"oi"  # o outro segue
        _, w3, l3 = await abrir(proxy, sai)
        assert b"403" in l3
        for w in (w1, w2, w3):
            w.close()
        processo.cancel()
        await asyncio.gather(processo, return_exceptions=True)
        for servidor in ecos:
            servidor.close()

    asyncio.run(cenario())


def test_tirar_o_destino_corta_a_requisicao_http_em_andamento():
    """Sem CONNECT, e com o destino parado: o corte não espera ninguém ler nem responder."""
    async def cenario():
        recebeu, fechou = asyncio.Event(), asyncio.Event()

        async def parado(reader, writer):
            await reader.readuntil(b"\r\n\r\n")
            recebeu.set()
            try:
                await reader.read()
            except ConnectionResetError:
                pass
            fechou.set()
            writer.close()

        destino = await asyncio.start_server(parado, "127.0.0.1", 0)
        porta = destino.sockets[0].getsockname()[1]
        viva = proxy.LiveAllowList(proxy.AllowList.from_pairs([("localhost", porta)]))
        servidor = await asyncio.start_server(
            lambda r, w: proxy.handle_client(r, w, viva, lambda *a: None), "127.0.0.1", 0)
        reader, writer = await asyncio.open_connection(*servidor.sockets[0].getsockname())
        writer.write(f"GET http://localhost:{porta}/ HTTP/1.1\r\n\r\n".encode())
        await asyncio.wait_for(recebeu.wait(), 5)
        assert viva.replace(proxy.AllowList.empty()) == 1
        await asyncio.wait_for(fechou.wait(), 5)
        try:
            assert await asyncio.wait_for(reader.read(), 5) == b""
        except ConnectionResetError:
            pass
        writer.close()
        servidor.close()
        destino.close()

    asyncio.run(cenario())
