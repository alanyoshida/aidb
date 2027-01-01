## MODIFIED Requirements

### Requirement: Edição e troca do valor
O portal SHALL permitir ao admin editar descrição, destino, cabeçalho e prefixo, e trocar o valor sem informar o anterior. Uma alteração de destino, cabeçalho, prefixo ou valor SHALL passar a valer em até 5 segundos, em todos os sistemas que usam o segredo, sem recriá-los e sem que seus donos precisem agir.

#### Scenario: Troca do valor alcança os sistemas
- **WHEN** um admin troca o valor de um segredo ativo em dois sistemas
- **THEN** as chamadas dos dois sistemas feitas 5 segundos depois usam o novo valor

#### Scenario: Edição sem informar o valor mantém o atual
- **WHEN** um admin altera só a descrição e deixa o campo do valor vazio
- **THEN** o valor guardado permanece o mesmo

### Requirement: Exclusão de segredo
O portal SHALL exigir confirmação para excluir um segredo, mostrando os sistemas que o usam, e SHALL, ao excluir, encerrar o uso em todos eles em até 5 segundos, sem recriá-los, e avisar os donos.

#### Scenario: Exclusão de segredo em uso
- **WHEN** um admin exclui um segredo ativo em um sistema
- **THEN** o portal mostra o sistema afetado, pede confirmação e, confirmada a exclusão, as chamadas desse sistema por esse segredo passam a ser recusadas em até 5 segundos e o dono recebe um aviso

#### Scenario: Cancelar a exclusão
- **WHEN** o admin cancela a confirmação
- **THEN** nada muda
