# Proposal

## Why

A barra superior e a tela de login mostram sempre o texto "AIDB". Uma instalação não consegue exibir a própria marca: nem um logo, nem outro nome.

## What Changes

- Um admin pode enviar um **logo** (imagem) e definir o **nome da marca**, numa nova aba "Marca" em Administração.
- Com logo, a barra superior e a tela de login mostram a imagem no lugar do texto "AIDB"; sem logo, mostram o nome da marca (padrão "AIDB").
- O logo e o nome valem para o portal inteiro; o admin pode remover o logo e voltar ao padrão.
- A mudança acompanha `capa-e-acoes-no-card-de-sistema` e reaproveita a mesma validação de imagem (PNG, JPEG ou WebP).

Fora de escopo: logo por sistema, favicon, o título da aba do navegador, e escolher cores da marca.

## Capabilities

### New Capabilities
- `portal-branding`: logo e nome da marca do portal — quem configura, formatos e limites do logo, onde aparecem (barra superior e login) e o comportamento padrão sem configuração.

### Modified Capabilities

## Impact

- `portal/appaiforge/models.py` e uma migração Alembic: nova tabela `portal_branding` (linha única).
- `portal/appaiforge/services/`: leitura e gravação da marca, com auditoria.
- Nova rota pública que serve o logo (a tela de login precisa dele antes da sessão).
- `ui/common.py` (barra), `ui/login.py` (duas ocorrências do texto) e `ui/admin.py` (nova aba).
- Testes unitários e de integração; sem mudança em containers, gate de SQL ou segredos.
