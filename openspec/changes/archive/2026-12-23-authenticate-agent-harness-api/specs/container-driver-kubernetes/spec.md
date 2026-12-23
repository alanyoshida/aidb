## MODIFIED Requirements

### Requirement: Portal alcança o harness de cada sistema pela rede interna do cluster
Quando o driver de provisionamento ativo é Kubernetes e o portal roda dentro do cluster, o
driver SHALL expor a porta do harness do agente de cada sistema com agente por um endereço
alcançável pelo portal através da rede interna do cluster. O driver SHALL NOT expor porta de
harness para sistemas só implantação, que não têm agente.

#### Scenario: Portal conversa com o harness do sistema
- **WHEN** o portal, rodando dentro do cluster, envia um pedido ao harness de um sistema
  provisionado pelo driver Kubernetes
- **THEN** o harness responde, incluindo o streaming de eventos da execução, exatamente como
  ocorre com um sistema provisionado pelo driver Docker

#### Scenario: Sistema só implantação não publica porta de harness
- **WHEN** o driver Kubernetes publica um sistema só implantação
- **THEN** o endereço interno do sistema expõe apenas a porta da app
