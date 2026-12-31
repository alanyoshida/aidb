## MODIFIED Requirements

### Requirement: Exclusão de segredo
O portal SHALL exigir confirmação para excluir um segredo, mostrando os sistemas que o usam, e SHALL, ao excluir, encerrar o uso em todos eles em até 5 segundos, sem recriá-los, e avisar os donos.

#### Scenario: Exclusão de segredo em uso
- **WHEN** um admin exclui um segredo ativo em um sistema
- **THEN** o portal mostra o sistema afetado, pede confirmação e, confirmada a exclusão, as chamadas desse sistema por esse segredo passam a ser recusadas em até 5 segundos e o dono recebe um aviso

#### Scenario: Cancelar a exclusão
- **WHEN** o admin cancela a confirmação
- **THEN** nada muda
