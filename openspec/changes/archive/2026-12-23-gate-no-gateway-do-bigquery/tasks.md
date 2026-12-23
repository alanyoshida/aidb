## 1. Classificador

- [x] 1.1 Parâmetro de dialeto nas funções públicas, três cópias idênticas
- [x] 1.2 `LOAD DATA`, `EXPORT DATA` e `EXTERNAL_QUERY` bloqueados

## 2. Gateway e sidecar

- [x] 2.1 `GateContext.dialect`, usado na decisão e enviado na auditoria
- [x] 2.2 `inspect_request` e aplicação do gate no gateway
- [x] 2.3 Sidecar entrega contexto e modo ao gateway

## 3. MCP e portal

- [x] 3.1 MCP do BigQuery classifica no dialeto dele
- [x] 3.2 Portal reclassifica a auditoria com o dialeto informado

## 4. Verificação

- [x] 4.1 Testes unitários do classificador, do gateway, do sidecar, do MCP e do portal
- [x] 4.2 Documentação
