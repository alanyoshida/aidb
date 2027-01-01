## ADDED Requirements

### Requirement: Troca de destinos sem reiniciar o sistema
Mudar o acesso à internet, o modo restrito ou a lista de domínios de um sistema SHALL valer em segundos, sem reiniciar a app nem o agente, em qualquer driver. O proxy SHALL cortar as conexões abertas para um destino que deixou de ser permitido. No driver Kubernetes, as conexões para os outros destinos SHALL continuar e, se a troca não puder ser aplicada, o proxy SHALL manter a última lista válida até a reconciliação completá-la.

#### Scenario: Internet desligada com o agente em uso
- **WHEN** um admin desliga o acesso à internet de um sistema em execução
- **THEN** em segundos o proxy recusa os destinos externos, e a app e a sessão do agente continuam no ar

#### Scenario: Domínio retirado com conexão aberta
- **WHEN** um admin tira, no driver Kubernetes, da lista do modo restrito um domínio para o qual há uma conexão aberta
- **THEN** essa conexão é encerrada, e as conexões para os outros destinos continuam

#### Scenario: Proxy sem lista
- **WHEN** o proxy inicia sem conseguir ler uma lista válida
- **THEN** ele recusa todos os destinos
