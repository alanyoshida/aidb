# Proposal

## Why

Na lista de sistemas, todo card é igual: um ícone, o nome e o estado. Para abrir a app é preciso entrar no detalhe do sistema, e não há como identificar um sistema de relance. Botões de ação no próprio card e uma capa (imagem ou cor com o nome) tornam a lista navegável e reconhecível.

## What Changes

- O card de cada sistema na lista passa a ter dois botões, cada um com **ícone**: **Abrir app** (ícone de abrir em nova aba; abre a app do sistema numa nova aba) e **Editar** (ícone de lápis; leva à tela do sistema, onde ele é editado).
- Cada sistema pode ter uma **imagem de capa**, enviada e removida na aba de configuração do sistema.
- Sem imagem de capa, o card exibe uma capa padrão em gradiente (**Aurora**, ciano → violeta → rosa) com o nome do sistema centralizado em texto branco.
- A imagem é guardada nos metadados do portal e servida só a quem tem acesso ao sistema.

Fora de escopo: escolher a capa na criação do sistema, recorte/edição da imagem, e escolher outra cor padrão por sistema.

## Capabilities

### New Capabilities
- `system-cover`: imagem de capa do sistema — envio, remoção, formatos e tamanho aceitos, acesso à imagem e a capa padrão quando não há imagem.

### Modified Capabilities
- `system-management`: a listagem de sistemas passa a oferecer, em cada card, as ações "Abrir app" e "Editar".

## Impact

- `portal/appaiforge/models.py` e uma migração Alembic: nova tabela de capas.
- `portal/appaiforge/services/systems.py`: salvar/remover capa, com auditoria.
- Nova rota HTTP autenticada para servir a imagem (junto das demais rotas do portal).
- `portal/appaiforge/ui/systems.py` (card) e `ui/system_detail.py` (aba de configuração); `ui/theme.py` (estilo da capa padrão).
- Testes unitários e de integração; sem mudança em containers, no gate de SQL nem em segredos.
