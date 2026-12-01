"""Log de auditoria: escape, busca, assinatura e contraste
(change auditoria-em-formato-de-log, tasks 1.1 e 1.3)."""

import pytest

from appaiforge.ui import audit_log as al
from appaiforge.ui import theme


def _line(**kw) -> al.LogLine:
    base = dict(time="2026-12-01 21:30:12", tag="bloqueada", text="DELETE FROM clientes", meta="agente · autor: ana@x.com")
    base.update(kw)
    return al.LogLine(**base)


def test_html_escapa_tudo_que_vem_da_auditoria():
    hostile = _line(
        tag="<script>alert(1)</script>",
        text="SELECT '<img src=x onerror=alert(1)>' & \"aspas\"",
        meta="</div><b>x</b>",
        testid='gate-decision:"><script>',
    )
    out = al.line_html(hostile)
    assert "<script>" not in out and "<img" not in out and "</div><b>" not in out
    assert "&lt;script&gt;" in out and "&amp;" in out and "&quot;aspas&quot;" in out
    assert 'data-testid="gate-decision:&quot;&gt;&lt;script&gt;"' in out


def test_linha_tem_horario_etiqueta_texto_e_meta_nessa_ordem():
    out = al.line_html(_line())
    assert out.index("af-log-ts") < out.index("af-log-tag") < out.index("af-log-msg") < out.index("af-log-meta")
    assert "[bloqueada]" in out  # a gravidade consta no texto, não só na cor


def test_severidade_desconhecida_vira_neutra_e_a_marca_segue_a_gravidade():
    assert "af-log-row--danger" in al.line_html(_line(severity="danger"))
    assert "af-log-row--neutral" in al.line_html(_line(severity="qualquer"))


def test_busca_exige_todos_os_termos_sem_diferenciar_maiusculas():
    lines = [_line(), _line(text="DROP TABLE vendas", tag="recusada")]
    assert len(al.filter_lines(lines, "")) == 2
    assert [l.tag for l in al.filter_lines(lines, "BLOQUEADA")] == ["bloqueada"]
    assert len(al.filter_lines(lines, "delete clientes")) == 1
    assert al.filter_lines(lines, "delete vendas") == []  # termos em linhas diferentes não casam
    assert len(al.filter_lines(lines, "ana@x.com")) == 2  # meta e horário também entram na busca
    assert len(al.filter_lines(lines, "2026-12-01")) == 2


def test_assinatura_so_muda_com_o_conteudo():
    a, b = [_line()], [_line()]
    assert al.signature(a) == al.signature(b)
    assert al.signature(a) != al.signature([_line(text="outro")])
    assert al.signature([]) != al.signature(a)


@pytest.mark.parametrize("carregados,limite,esperado", [
    (0, 500, "0 registros carregados."),
    (1, 500, "1 registro carregado."),
    (42, 500, "42 registros carregados."),
    (500, 500, "Mostrando os 500 mais recentes; podem existir registros mais antigos."),
])
def test_rodape_informa_total_e_limite(carregados, limite, esperado):
    assert al.footer_text(carregados, limite) == esperado


def test_formato_do_horario_no_fuso_de_exibicao():
    out = al.format_time("2026-12-01T21:30:12+00:00")
    assert len(out) == 19 and out[4] == "-" and out[10] == " "
    assert al.format_time("lixo") == ""


# --- contraste (spec portal-theming: WCAG AA nas 12 combinações) ---

def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _lum(h: str) -> float:
    lin = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(c / 255) for c in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("mode,accent", [(m, a) for m in theme.MODES for a in theme.ACCENTS])
def test_texto_do_log_passa_em_aa_sobre_a_superficie(mode, accent):
    t = theme.tokens(mode, accent)
    surface = t["--ap-surface-2"]
    assert _contrast(t["--ap-text"], surface) >= 4.5, f"{mode}-{accent}: texto"
    assert _contrast(t["--ap-muted"], surface) >= 4.5, f"{mode}-{accent}: horário/meta"
    for token in ("--ap-danger", "--ap-warning", "--ap-success", "--ap-accent"):
        assert _contrast(t[token], surface) >= 3.0, f"{mode}-{accent}: marca lateral {token}"
