"""Opções do seletor de modelo em "Editar provedor/modelo": ordem alfabética, sem duplicar o atual."""

from appaiforge.ui import system_detail


def _provider(monkeypatch, models):
    monkeypatch.setattr(system_detail.catalog, "get_provider", lambda _pid: {"models": models})


def test_modelos_em_ordem_alfabetica_sem_diferenciar_maiusculas(monkeypatch):
    _provider(monkeypatch, ["z-ai/glm-5.3", "Anthropic/claude-x", "anthropic/claude-sonnet-5.5", "openai/gpt-6"])
    assert system_detail._catalog_models("openrouter") == [
        "anthropic/claude-sonnet-5.5", "Anthropic/claude-x", "openai/gpt-6", "z-ai/glm-5.3",
    ]


def test_modelo_atual_fica_na_posicao_alfabetica_sem_duplicar(monkeypatch):
    _provider(monkeypatch, ["b", "c", "a"])
    assert system_detail._catalog_models("p", "b") == ["a", "b", "c"]


def test_modelo_atual_fora_do_catalogo_continua_na_lista(monkeypatch):
    _provider(monkeypatch, ["b", "c"])
    assert system_detail._catalog_models("p", "a-antigo") == ["a-antigo", "b", "c"]


def test_provedor_inexistente(monkeypatch):
    monkeypatch.setattr(system_detail.catalog, "get_provider", lambda _pid: None)
    assert system_detail._catalog_models("nao-existe") == []
    assert system_detail._catalog_models("nao-existe", "m") == ["m"]
