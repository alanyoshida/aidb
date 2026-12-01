# Design

## Context

- A lista (`ui/systems.py`) é um grid de `ui.card` cujo clique navega para `/systems/{id}`; a tela do sistema já tem o botão "Abrir app" (`/entry/{slug}` em nova aba, só funciona com o sistema `active`) e a aba de configuração, onde nome e provedor são editados com `can_manage_system` + auditoria (`services/systems.py`).
- O portal não tem diretório persistente próprio para arquivos de usuário (só workspaces/configs dos sistemas); o que persiste são os metadados no Postgres. Migrações Alembic encadeadas ao head atual.
- `AGENTS.md` pede tokens `--ap-*` na UI e contraste WCAG AA nas 12 combinações de tema.

## Goals / Non-Goals

**Goals:**
- Botões no card sem quebrar o clique no card nem a visibilidade por permissão.
- Capa por imagem, com a imagem protegida pela mesma regra de visibilidade da lista.
- Capa padrão idêntica em todos os temas e legível.

**Non-Goals:**
- Recorte/redimensionamento no servidor, galeria de capas, capa na criação do sistema.
- Cor padrão diferente por sistema (a Aurora é a única capa padrão).

## Decisions

**D1 — Imagem no Postgres, em tabela própria `system_covers`.** Colunas: `system_id` (PK, FK `systems.id`), `content_type`, `data` (`LargeBinary`), `updated_at`. Com tabela separada, `select(System)` — usado na lista e em todo o portal — nunca carrega os bytes; a lista só consulta quais `system_id` têm capa. *Alternativas:* arquivo em volume (o portal não tem volume próprio de dados e o Kubernetes exigiria PVC só para isso); coluna `bytea` em `systems` (arrastaria até 2 MB por linha em cada leitura de `System`).

**D2 — Limites e validação pelo conteúdo.** Até 2 MB e só PNG, JPEG e WebP, identificados pelos bytes iniciais (assinatura do arquivo); o `content_type` guardado é o detectado, nunca o declarado. SVG fica de fora de propósito: serve script e vira XSS ao ser aberto direto. A resposta leva `X-Content-Type-Options: nosniff`.

**D3 — Rota `GET /systems/{system_id}/cover` no FastAPI, com cookie de sessão.** Mesmo padrão de `edge_auth`: `auth.resolve_principal(cookie)` → 401 sem sessão; `can_access_system` → 404 (não revela que o sistema existe) sem acesso; 404 também sem capa. Cache `private` (nunca compartilhado) e a URL leva `?v=<updated_at>`, que muda a cada troca, então o navegador pode guardar a imagem sem mostrar capa velha. *Alternativa:* `app.add_static_files`/URL pública — descartada, ignoraria a visibilidade.

**D4 — Serviço `set_system_cover` / `remove_system_cover` em `services/systems.py`**, com `can_manage_system` (como `rename_system`) e auditoria `system.cover.set` / `system.cover.remove` com tipo e tamanho — nunca os bytes. Os erros de validação são exceções do serviço, mostradas na UI por `notify()`.

**D5 — Envio na aba de configuração** com `ui.upload` (`max_file_size`, `accept`, `auto_upload`), pré-visualização da capa atual e botão "Remover capa". O limite do componente é só conforto de UX; o serviço valida de novo (o navegador não é fronteira de confiança).

**D6 — Card: capa no topo, botões embaixo, `click.stop` nos botões.** Os dois botões levam ícone Material (`open_in_new` e `edit`, os mesmos da tela do sistema e da renomeação), via o parâmetro `icon` do `ui.button`. "Abrir app" reaproveita `/entry/{slug}` em nova aba (a mesma ação da tela do sistema) e fica desabilitado, com tooltip, fora do estado `active`. "Editar" só aparece com `can_manage_system` (dono/admin), porque é isso que a tela de edição permite; quem tem acesso só por grupo vê apenas "Abrir app". A lista precisa então do `System` completo (ou de `owner_id`) por linha, não só da tupla atual.

**D7 — Aurora como classe CSS em `ui/theme.py`** (`.af-cover-aurora`: `linear-gradient(135deg, #0891b2, #7c3aed 55%, #db2777)`), com o nome em branco, negrito, ≥ 1,25 rem (texto grande no WCAG). Não usa tokens de tema porque a capa é conteúdo, igual nos 12 temas; o contraste branco sobre o ponto mais claro (`#0891b2`, ≈ 3,7:1) cumpre AA para texto grande, e isso entra como teste.

## Risks / Trade-offs

- [Imagens no Postgres engordam o banco e os backups] → limite de 2 MB e uma capa por sistema; para dezenas de sistemas é desprezível.
- [Upload de arquivo malicioso] → validação por assinatura, sem SVG, `nosniff`, servido só autenticado; nunca é executado nem processado no servidor.
- [Cache mostra capa antiga] → `?v=<updated_at>` na URL.
- [Branco sobre `#0891b2` fica perto do mínimo AA] → só vale para texto grande; se o tamanho do nome diminuir num breakpoint, o teste de contraste falha antes de chegar à tela.

## Migration Plan

Migração Alembic cria `system_covers` (só adiciona, sem tocar em `systems`); sistemas existentes ficam sem capa e passam a mostrar a Aurora. Rollback: remover a tabela (`downgrade`); nada mais depende dela. Sem mudança em containers dos sistemas.
