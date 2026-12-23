# Spec Delta

## ADDED Requirements

### Requirement: Arquivamento e exclusão pelo admin
O portal SHALL permitir que somente administradores arquivem um sistema — desativando acessos e o container, preservando o workspace — e executem a exclusão definitiva, removendo container, workspace e a config do sistema gerada pelo portal. As duas ações SHALL exigir confirmação que diga o que acontece com a app.

#### Scenario: Admin arquiva sistema
- **WHEN** um admin arquiva um sistema e confirma
- **THEN** o container para, o sistema sai das listas de acesso e o workspace permanece guardado

#### Scenario: Confirmação do arquivamento
- **WHEN** um admin aciona "Arquivar"
- **THEN** o portal avisa que a app sai do ar e que o portal não oferece desarquivar, e só prossegue depois da confirmação

#### Scenario: Dono não arquiva
- **WHEN** um pedido de arquivamento chega em nome do dono, que não é admin
- **THEN** o portal recusa e o sistema continua ativo

#### Scenario: Admin exclui definitivamente
- **WHEN** um admin exclui um sistema arquivado e confirma
- **THEN** container e workspace são removidos permanentemente

#### Scenario: Exclusão não deixa config órfã
- **WHEN** um admin exclui definitivamente um sistema
- **THEN** a pasta de config do sistema no portal (config do agente e perfil de runtime) também é removida
- **AND** outro sistema não é afetado

## REMOVED Requirements

### Requirement: Arquivamento e exclusão de sistema
**Reason**: O arquivamento passa do dono para o admin e ganha confirmação.
**Migration**: Sistemas já arquivados não mudam. Ver "Arquivamento e exclusão pelo admin".
