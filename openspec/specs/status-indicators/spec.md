# status-indicators Specification

## Purpose
Define o padrão visual dos estados no portal: um círculo colorido com a palavra do estado ao lado, igual em todas as telas, para que o estado seja reconhecido de relance e nunca dependa só da cor.

## Requirements

### Requirement: Estados como círculo colorido com a palavra ao lado
O portal SHALL exibir todo estado (do sistema, da saúde de uma conexão de banco, de uma implantação ou versão implantada, do vínculo com o repositório, de uma chave de provedor e de um usuário ativo ou inativo) como um círculo colorido seguido da palavra do estado, sem fundo de etiqueta: verde para o estado saudável ou ativo, âmbar para atenção ou em andamento, vermelho para falha, cinza para neutro ou ainda não verificado, e um ícone amarelo para arquivado.

#### Scenario: Conexão saudável
- **WHEN** uma conexão de banco está saudável
- **THEN** a tela mostra um círculo verde e a palavra "saudável" ao lado

#### Scenario: Conexão degradada
- **WHEN** uma conexão de banco está degradada
- **THEN** a tela mostra um círculo vermelho e a palavra "degradada" ao lado

#### Scenario: Implantação e repositório
- **WHEN** o histórico de implantações mostra uma implantação com sucesso e outra com falha, e o vínculo com o repositório está sincronizado
- **THEN** cada uma aparece com seu círculo (verde para sucesso e sincronizado, vermelho para falha) e a palavra ao lado

#### Scenario: Chave de provedor
- **WHEN** um provedor de LLM tem chave configurada e outro não
- **THEN** o primeiro mostra um círculo verde com "configurada" e o outro um círculo cinza com "sem chave"

### Requirement: Estado legível além da cor
O estado SHALL ser dado também pela palavra, nunca só pela cor, e o círculo SHALL ter contraste legível nos temas do portal. Etiquetas que não expressam estado, como tipo de banco, modo de acesso e capacidades de usuário, SHALL continuar como etiquetas comuns.

#### Scenario: Rótulo que não é estado
- **WHEN** uma conexão mostra o modo de acesso "Leitura e escrita"
- **THEN** o modo continua como etiqueta comum, sem círculo
