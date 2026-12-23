## ADDED Requirements

### Requirement: Regra de portas vale para todo protocolo de fluxo
No modo `sandboxed`, o supervisor SHALL negar, ao agente e à app gerada, a criação de socket IP de fluxo com protocolo diferente de TCP, para que a regra de portas não seja contornada por MPTCP ou SCTP. O erro devolvido SHALL ser o de protocolo não suportado, para que programas que tentam MPTCP por padrão voltem ao TCP comum.

#### Scenario: MPTCP para uma porta negada
- **WHEN** o agente confinado, a app gerada ou um processo filho deles tenta abrir um socket MPTCP
- **THEN** a criação do socket falha com protocolo não suportado, e nenhuma conexão é aberta

#### Scenario: TCP comum segue funcionando
- **WHEN** o mesmo processo abre um socket TCP comum, em IPv4 ou IPv6
- **THEN** o socket é criado normalmente, e a conexão segue a regra de portas
