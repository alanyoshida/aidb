## RENAMED Requirements

- FROM: `### Requirement: Revogação e mudança de limite com efeito imediato`
- TO: `### Requirement: Revogação e mudança de limite em até 5 segundos`

## MODIFIED Requirements

### Requirement: Revogação e mudança de limite em até 5 segundos
O portal SHALL permitir que um admin revogue a autorização de um sistema ou altere seu limite de chamadas. Com o portal ao alcance do gateway, a revogação SHALL fazer as novas chamadas daquele sistema por aquele segredo serem recusadas em até 5 segundos, e o novo limite SHALL valer no mesmo prazo, sem ação do dono e sem recriar o sistema.

#### Scenario: Revogação
- **WHEN** um admin revoga a autorização do segredo "OpenAI" para o sistema X
- **THEN** uma chamada do sistema X por aquele alias, 5 segundos depois, é recusada, e o segredo deixa de aparecer como disponível no sistema

#### Scenario: Redução do limite
- **WHEN** um admin reduz o limite de 60 para 10 chamadas por minuto
- **THEN** o gateway passa a aplicar o limite de 10 em até 5 segundos, sem que o dono precise reativar

#### Scenario: Revogação da última API
- **WHEN** um admin revoga a única autorização ativa do sistema X
- **THEN** o container da app não é recriado, e as chamadas pelo alias são recusadas
