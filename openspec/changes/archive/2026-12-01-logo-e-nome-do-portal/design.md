# Design

## Context

- A marca é o texto fixo `ui.label("AIDB")` em `ui/common.py` (barra, em todas as páginas autenticadas) e em `ui/login.py` (duas variantes do formulário). Não existe tabela de configurações do portal; a única tabela de instância é `portal_instance` (modo de autenticação, linha única).
- A administração (`ui/admin.py`) é uma página com abas. Admin é o único papel que altera configuração do portal.
- A change `capa-e-acoes-no-card-de-sistema` define a validação de imagem por assinatura do arquivo (PNG, JPEG, WebP; sem SVG); esta change a reaproveita e deve ser aplicada depois dela.

## Goals / Non-Goals

**Goals:**
- Um único lugar para a marca, lido por barra e login, com padrão idêntico ao atual.
- Logo servido sem sessão, sem abrir risco de conteúdo ativo.

**Non-Goals:**
- Marca por sistema, favicon, título da aba, cores da marca, recorte da imagem.

## Decisions

**D1 — Tabela `portal_branding` de linha única** (`id=1`, `brand_name`, `logo_content_type`, `logo_data`, `logo_updated_at`, `updated_at`), no estilo de `portal_instance`. `logo_data` é coluna `deferred`: a barra consulta o nome e a versão do logo a cada página, e esses bytes só são lidos pela rota que serve a imagem. *Alternativa:* chave-valor genérica de configurações — descartada, não há outro uso hoje e o logo precisa de bytes e tipo.

**D2 — Sem linha = padrão.** Ausência da linha, ou nome vazio herdado, equivale a "AIDB" sem logo; nenhuma migração de dados e nenhum seed. A função de leitura devolve sempre um objeto de marca completo (`nome`, `versão do logo` ou nulo).

**D3 — Validação reaproveitada, limite de 1 MB.** O logo usa o mesmo validador de assinatura de imagem da capa (extraído para `services/images.py`), com limite próprio de 1 MB e o tipo detectado, nunca o declarado. Sem SVG pelo mesmo motivo: serve script se aberto direto.

**D4 — Rota pública `GET /branding/logo`**, com `Content-Type` detectado, `X-Content-Type-Options: nosniff`, `Cache-Control: public, max-age=86400` e `?v=<logo_updated_at>` na URL para invalidar na troca. É pública de propósito: a tela de login a exibe antes da sessão, e um logo não é segredo. Não passa pelo Traefik de apps (`/apps/*`).

**D5 — Serviço `services/branding.py`** com `get_branding`, `set_brand_name`, `set_logo`, `remove_logo`; só admin (`user.is_admin`), com auditoria `portal.branding.name`, `portal.branding.logo.set` e `portal.branding.logo.remove` com tipo e tamanho, nunca os bytes. Erros de validação sobem como exceção do serviço e a UI os mostra por `notify()`.

**D6 — UI.** Nova aba "Marca" em Administração: campo do nome, pré-visualização do logo atual (sobre a cor da barra), `ui.upload` e "Remover logo". Na barra e no login um helper único (`render_brand(...)` em `ui/common.py`) desenha `<img>` (altura 32 px na barra, 48 px no login, `alt` = nome) ou o `ui.label` atual, mantendo as classes e o clique para `/`. O texto continua como hoje nos três pontos quando não há logo.

**D7 — Logo não é tematizado.** A imagem é do admin e aparece sobre as cores do tema ativo; o contraste do logo é responsabilidade de quem o envia (PNG com fundo transparente funciona nos temas escuros e claros se for neutro). A pré-visualização na aba mostra o logo na barra de cada tema para o admin conferir.

## Risks / Trade-offs

- [Logo ilegível em algum tema] → pré-visualização nos temas na própria aba; sem tratamento automático.
- [Rota pública expõe o logo] → é o propósito; nada além do logo é servido, sem sessão nem dados do sistema.
- [Consulta extra a cada página] → uma linha, sem os bytes do logo (`deferred`).
- [Ordem de aplicação] → depende do validador de imagem da outra change; aplicar `capa-e-acoes-no-card-de-sistema` primeiro.

## Migration Plan

Migração Alembic cria `portal_branding` vazia (encadeada ao head, que a outra change já terá movido). Sem linha, tudo continua "AIDB". Rollback: `downgrade` remove a tabela.
