# Spec Delta

## ADDED Requirements

### Requirement: Dono implanta, admin configura
Num sistema só implantação, o portal SHALL permitir que o dono ou um admin implante uma versão e volte a uma anterior, inclusive num portal de produção. A ligação ao repositório, o padrão de tags, o modo automático e o webhook, com seu segredo, SHALL ser visíveis e alteráveis somente por admins.

#### Scenario: Dono implanta em produção
- **WHEN** num portal de produção o dono, que é editor, implanta uma tag verificada
- **THEN** a versão é implantada e o histórico registra o dono como autor

#### Scenario: Dono não vê o webhook
- **WHEN** o dono que não é admin abre o sistema
- **THEN** a tela mostra versões e histórico, sem chave, endereço do repositório, modo automático nem segredo do webhook

#### Scenario: Sistema ainda sem repositório
- **WHEN** o dono abre um sistema só implantação sem repositório ligado
- **THEN** a tela explica que um administrador precisa ligá-lo e oferece "Pedir ao administrador"

#### Scenario: Membro de grupo não implanta
- **WHEN** um usuário com acesso ao sistema só por grupo tenta implantar uma versão
- **THEN** o portal recusa com mensagem de permissão insuficiente

## MODIFIED Requirements

### Requirement: Repositório de origem com chave só de leitura
O portal SHALL vincular cada sistema só implantação a um repositório GitLab com chave de implantação própria, exibida para cadastro só de leitura, identidade do servidor confirmada por um admin, branch de destino (padrão `main`) e padrão de tags (padrão `v*`). O portal SHALL NOT escrever nada no repositório.

#### Scenario: Padrões ao configurar
- **WHEN** o admin informa só o endereço do repositório
- **THEN** a branch de destino fica `main` e o padrão de tags fica `v*`

#### Scenario: Nada é escrito no repositório
- **WHEN** um sistema só implantação lista tags e implanta versões
- **THEN** nenhuma branch, tag ou commit do repositório remoto é criado ou alterado

### Requirement: Detecção por consulta periódica ou webhook
No modo automático, o portal SHALL detectar tags novas por consulta periódica ao repositório ou por webhook do GitLab, conforme escolhido por um admin no sistema. O webhook SHALL exigir o segredo do sistema e SHALL apenas disparar uma verificação do repositório, sem confiar em tag ou commit informados no corpo da chamada.

#### Scenario: Consulta periódica
- **WHEN** o sistema usa consulta periódica e surge uma tag nova
- **THEN** a tag é implantada até o fim do intervalo de consulta seguinte

#### Scenario: Webhook válido
- **WHEN** o GitLab chama o webhook do sistema com o segredo correto depois de criar uma tag
- **THEN** o portal verifica o repositório e implanta a tag nova, se houver

#### Scenario: Webhook com segredo errado
- **WHEN** o webhook é chamado sem o segredo do sistema ou com outro segredo
- **THEN** a chamada é recusada e nada é verificado nem implantado

#### Scenario: Corpo do webhook não é confiado
- **WHEN** o webhook chega com o segredo correto mas o corpo cita uma tag ou commit que não existem no repositório
- **THEN** nada é implantado além do que a verificação do repositório encontrar
