# Tasks

## 1. Estrutura da barra lateral

- [x] 1.1 Em `ui/system_detail.py`, trocar o `ui.tabs` horizontal por `ui.left_drawer` com `ui.tabs` vertical ligado aos mesmos `ui.tab_panels`, mantendo os `data-testid` das abas. Verificar: no navegador, as 8 seções abrem pela barra e o teste E2E das abas (`tests/e2e`) segue verde.
- [x] 1.2 Aplicar o mesmo à `_render_deploy_only_tabs`. Verificar: no navegador, um sistema só implantação mostra a barra só com as suas seções.

## 2. Hambúrguer e comportamento responsivo

- [x] 2.1 Parâmetro opcional em `render_header` (`ui/common.py`) que desenha o botão hambúrguer (`aria-label`) e o liga ao drawer; demais páginas inalteradas. Verificar: no navegador, a lista de sistemas não mostra o botão e a tela do sistema mostra.
- [x] 2.2 Modo mini (só ícones + tooltip) em tela larga e overlay fechado abaixo de 1024 px, fechando ao escolher uma seção. Verificar: no navegador em 1280, 768 e 360 px, nenhuma seção fica inalcançável; Enter/Espaço no hambúrguer alterna.
- [x] 2.3 Lembrar recolhido/expandido no `localStorage`. Verificar: recolher, recarregar e abrir outro sistema mantém recolhido.

## 3. Seção na URL

- [x] 3.1 Gravar a seção ativa em `?tab=` sem recarregar, ler na abertura (id inválido ou sem permissão cai na inicial) e fazer `_sync_url` do chat preservar `tab` e `session`. Verificar: teste unitário da resolução do `tab`; no navegador, trocar de tema em "Auditoria" reabre "Auditoria".

## 4. Cabeçalho e aparência

- [x] 4.1 Cabeçalho único (migalhas, nome, `/slug`, estado, provedor/modelo, ação) e container com largura máxima e espaçamento comuns às seções; sem cores novas fora dos tokens `--ap-*`. Verificar: no navegador, o cabeçalho não muda ao trocar de seção e o grid segue legível em 360 px.
- [x] 4.2 Estilo da barra lateral em `ui/theme.py` (item ativo, hover, foco visível, modo mini). Verificar: o teste de contraste dos 12 temas existente passa e a inspeção visual em 2 temas claros e 2 escuros está correta.

## 5. Verificação final

- [x] 5.1 Atualizar o E2E existente para a barra lateral (abrir seção, recolher, recarregar mantém a seção). Verificar: `uv run pytest tests/e2e -k sidebar`.
- [x] 5.2 `uv run pytest tests/unit tests/bdd` e `openspec validate sidebar-lateral-do-sistema`. Verificar: ambos sem falhas.

## Workflow follow-up

- Arquivar esta change junto com as outras duas na mesma branch, antes da PR.
- Atualizar `docs/guia-de-uso.md` com a navegação lateral.
