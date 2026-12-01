# Proposal

## Why

Na lista, a capa padrão em gradiente Aurora (ciano, violeta e rosa) destoa de qualquer tema e cria um contraste forte com o resto da página, e o estado do sistema aparece como uma etiqueta colorida pesada ao lado de botões já coloridos. A capa deve acompanhar a cor do tema, e o estado deve ser um indicador discreto: um círculo colorido com o texto ao lado.

## What Changes

- A **capa padrão** passa a ser um gradiente suave derivado da **cor de destaque do tema** ativo (tons claros do destaque sobre a superfície), com o nome do sistema em texto do tema, no lugar do Aurora fixo e do texto branco.
- Todo **estado** do portal passa a seguir o mesmo padrão — **círculo colorido com a palavra ao lado** (saudável de uma conexão, implantação, repositório, chave configurada, usuário ativo). Para o sistema:  **círculo verde com o texto "ativo" ao lado**; **ícone amarelo com "arquivado"**; círculo âmbar para "provisionando" e vermelho para "erro". O texto continua sempre presente, e o indicador vale na lista de sistemas e no cabeçalho da tela do sistema.

Fora de escopo: etiquetas que não expressam estado (tipo de banco, modo de acesso, capacidades) e animações.

## Capabilities

### New Capabilities
- `status-indicators`: o padrão visual dos estados do portal (círculo colorido com a palavra ao lado).

### Modified Capabilities
- `system-cover`: a capa padrão sem imagem deixa de ser o gradiente Aurora fixo e passa a seguir a cor do tema.
- `system-management`: o estado do sistema ganha um indicador visual padronizado (círculo ou ícone colorido com o texto ao lado).

## Impact

- `portal/appaiforge/ui/theme.py` (capa padrão e indicador de estado, mais o token do ícone amarelo), `ui/systems.py`, `ui/system_detail.py`, `ui/databases.py`, `ui/deploy_tab.py`, `ui/admin.py` e o módulo `ui/status.py` (`render_dot` e tons).
- Os testes E2E que esperam o texto "ativo" numa etiqueta (`.q-badge`) continuam valendo: o indicador segue sendo uma etiqueta com o mesmo texto.
- Sem mudança de dados, rotas ou permissões.
