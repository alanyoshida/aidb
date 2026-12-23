## ADDED Requirements

### Requirement: Credenciais do Pod de sistema guardadas em Secret
O driver Kubernetes SHALL guardar num Secret por sistema as credenciais que os containers do Pod recebem por variável de ambiente (conexões de banco, credencial do provedor de LLM, segredo de identidade, tokens internos), referenciando-o no Pod, sem o valor no spec. O portal SHALL escrever esse Secret sem precisar de permissão para ler Secrets, e SHALL apagá-lo junto com o Pod no arquivamento.

#### Scenario: Leitura do spec do Pod
- **WHEN** alguém com permissão só de ler Pods consulta o Pod de um sistema com conexão de banco
- **THEN** nenhuma credencial aparece no spec, só a referência ao Secret

#### Scenario: Sistema arquivado
- **WHEN** um sistema é arquivado
- **THEN** o Secret dele é apagado
