# Proposal

## Why

A barra superior tem dois botões soltos, "Bancos de dados" e "Administração", e para chegar a uma página da Administração (Usuários, Grupos, Provedores de LLM, Auditoria de gestão, Guidelines, Marca) é preciso entrar nela e escolher numa faixa de abas horizontais, diferente da navegação lateral do sistema. Um menu suspenso na barra leva direto a cada página e a mesma barra lateral retrátil do sistema deixa a Administração consistente com o resto do portal.

## What Changes

- Para admins, "Administração" na barra vira um **botão com menu suspenso**: o rótulo continua levando à Administração; a seta abre um menu com uma entrada por página (Usuários, Grupos, Provedores de LLM, Auditoria de gestão, Guidelines, Marca) e **Bancos de dados**.
- "Bancos de dados" deixa de ser um botão separado para o admin e passa a ser uma entrada desse menu.
- A página de Administração troca as abas horizontais por uma **barra lateral retrátil** à esquerda, igual à do sistema: hambúrguer na barra superior, modo mini só com ícones, estado lembrado e página aberta na URL. O código da barra lateral é extraído para um componente compartilhado.
- Cada página da Administração e cada seção da tela do sistema ganha um **cabeçalho** com ícone, título e **subtítulo** que diz onde o usuário está e para que serve a página.
- A página de Administração abre na página pedida (`/admin?tab=<página>`), grava a página aberta na URL ao trocar de aba e cai em Usuários se o endereço pedir uma página desconhecida.
- Quem tem a capacidade de DB Manager mas não é admin continua vendo o botão "Bancos de dados" na barra, sem menu: não vê nem acessa a Administração.

Fora de escopo: mexer em permissões e no conteúdo (além do cabeçalho) de cada página.

## Capabilities

### New Capabilities
- `portal-navigation`: navegação global do portal pela barra superior — o menu de Administração, suas entradas por permissão e a abertura direta em cada página da Administração.

### Modified Capabilities

## Impact

- `portal/appaiforge/ui/common.py` (`render_header`, lista das páginas da Administração), novo `ui/sidebar.py` (barra lateral extraída de `ui/system_detail.py`), `ui/admin.py` (barra lateral, `?tab=` e subtítulos), `ui/system_detail.py` (subtítulos das seções) e `ui/theme.py` (estilo do cabeçalho de página).
- Os testes E2E que clicam no botão "Administração" seguem valendo (o rótulo continua navegando) e os que clicam em abas da Administração (`get_by_role("tab")`) também, pois a barra lateral mantém o papel de aba; os que usam o botão "Bancos de dados" como admin passam a abrir o menu antes.
- Sem mudança de dados, rotas ou permissões.
