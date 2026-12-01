# Tasks

## 1. Capa na cor do tema

- [x] 1.1 Trocar `.af-cover-aurora` por `.af-cover-default` em `ui/theme.py` (gradiente suave do destaque, texto `--ap-text`) e nos usos de `ui/systems.py` e `ui/system_detail.py`; substituir o teste de contraste do Aurora por um das 12 combinações. Verificar: teste unitário e, no navegador, a lista em dois temas claros e dois escuros sem contraste forte.

## 2. Indicador de estado

- [x] 2.1 Token `--ap-archived` e estilos `af-status*` em `ui/theme.py`; módulo `ui/status.py` (`render_status`, `set_status`, rótulos); usar na lista e no cabeçalho do sistema (atualização periódica). Verificar: testes unitários (rótulos, classes por estado, contraste dos indicadores nas 12 combinações) e, no navegador, círculo verde com "ativo" e ícone amarelo com "arquivado".

- [x] 2.2 Estender o padrão aos demais estados (saúde da conexão em `ui/databases.py`, versões e histórico de implantação em `ui/deploy_tab.py`, estado do repositório e conexão inativa em `ui/system_detail.py`, chave configurada e usuário ativo em `ui/admin.py`). Verificar: testes unitários (tons, tradução das cores antigas, ausência das etiquetas coloridas antigas) e, no navegador, "saudável", "configurada" e "ativo" com círculo verde e a palavra ao lado.

## 3. Verificação final

- [x] 3.1 Rodar os E2E que esperam o texto "ativo" e a suíte unit/BDD; `openspec validate status-e-capa-na-cor-do-tema`. Verificar: sem falhas.

## Workflow follow-up

- Arquivar a change na mesma branch antes da PR e atualizar `docs/guia-de-uso.md` (capa padrão e indicador de estado).
