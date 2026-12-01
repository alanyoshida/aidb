# Proposal

## Why

Dentro de um sistema, a navegação é uma faixa de 8 abas no topo da tela (Chat, Editor, Conexões, Domínios, Checkpoints, Repositório, Configurações, Auditoria). Ela ocupa a largura toda, precisa de setas em telas estreitas, deixa seções fora da vista e dá à tela um aspecto de formulário, não de produto. Uma barra lateral retrátil é o padrão de aplicações de gestão e libera a área de conteúdo.

## What Changes

- A navegação do sistema passa a ser uma **barra lateral à esquerda**, com ícone e nome de cada seção, no lugar das abas horizontais.
- Um botão **hambúrguer** na barra superior recolhe e expande a barra lateral: recolhida, ela vira uma coluna só de ícones (com dica de nome ao passar o mouse); em telas estreitas ela abre sobre o conteúdo e começa fechada.
- O estado recolhido/expandido é **lembrado** entre visitas, e a seção aberta fica na URL, para sobreviver ao recarregamento (que hoje a troca de tema já provoca).
- Cabeçalho da tela do sistema reorganizado (migalhas, nome, estado e ações numa faixa só) e conteúdo com largura e espaçamento consistentes, para um aspecto mais profissional.
- O mesmo vale para sistemas só implantação, com as seções que eles têm.

Fora de escopo: reorganizar a barra superior global (Bancos de dados, Administração, tema, usuário), a lista de sistemas, novas seções ou mudar o conteúdo de cada seção.

## Capabilities

### New Capabilities
- `system-navigation`: navegação lateral dentro de um sistema — seções, recolher e expandir, memória do estado, comportamento em telas estreitas e seção ativa na URL.

### Modified Capabilities

## Impact

- `portal/appaiforge/ui/system_detail.py` (estrutura da página, abas → seções da barra lateral, cabeçalho), `ui/common.py` (botão hambúrguer na barra superior das páginas com barra lateral) e `ui/theme.py` (estilo da barra lateral nos temas).
- Sem mudança de dados, rotas HTTP, permissões ou containers.
- Toca os mesmos arquivos das changes `capa-e-acoes-no-card-de-sistema` e `logo-e-nome-do-portal`; aplicar depois delas.
