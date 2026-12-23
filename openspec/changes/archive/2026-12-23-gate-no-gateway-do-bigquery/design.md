## Context

O gateway do BigQuery é um proxy HTTP da API REST v2. O gate dos outros bancos mora no protocolo de rede; aqui mora no corpo e no caminho do pedido.

## Goals / Non-Goals

**Goals:** as mesmas classes do gate valendo para o que a app faz no BigQuery, em sombra e em enforce.

**Non-Goals:**
- SQL legado do BigQuery: não é interpretado e conta como bloqueado.
- Gate do componente `dbgate` embutido na app gerada: segue no dialeto padrão.
- Storage Read API (gRPC): já não passa pelo gateway.

## Decisions

- **Dialeto como parâmetro com padrão.** `classify`, `is_read_only`, `is_write` e `is_additive_ddl` ganham `dialect="postgres"`. Quem não passa nada mantém o comportamento. Dialeto desconhecido cai no padrão, que recusa o que não entende.
- **Dialeto no contexto do gate.** `GateContext.dialect` é lido por `gate_policy.decide` e enviado na auditoria. O portal reclassifica com ele, mantendo o classificador do portal como fonte da classe gravada.
- **REST sem SQL é bloqueado, não traduzido.** Tentar converter `DELETE /tables/x` em `DROP TABLE` criaria um segundo classificador. O pedido é descrito em texto (`API REST do BigQuery: <método> <caminho>`) e gravado como bloqueado.
- **Lista do que passa, não do que é recusado.** Passam leitura (GET), `insertAll`, cancelar ou apagar o registro de um job e ler política. Qualquer outro método de escrita é bloqueado, inclusive o que a API ganhar no futuro.
- **`WRITE_TRUNCATE` com tabela de destino é bloqueado.** Um `SELECT` com esse destino substitui a tabela inteira sem nenhuma palavra destrutiva no SQL.
- **Corpo ilegível é bloqueado.** JSON inválido ou sem consulta. Corpo em gzip é descomprimido antes.

## Risks / Trade-offs

- App que usa `load_table_from_*` ou cria tabela pela API para de funcionar em enforce → mesma regra que já vale para DDL nos outros bancos; em sombra só audita.
- O parser pode não conhecer sintaxe nova do BigQuery → conta como bloqueada, que é a postura do módulo.
