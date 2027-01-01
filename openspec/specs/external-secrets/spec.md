# external-secrets Specification

## Purpose
Define o catálogo de segredos externos do portal: as credenciais de APIs de terceiros que as apps geradas usam por meio do gateway de saída, quem as gere e como o valor é protegido.

## Requirements

### Requirement: Catálogo de segredos gerido por admin
O portal SHALL manter um catálogo de segredos externos e SHALL permitir somente a admins criar, editar e excluir segredos. Cada segredo SHALL ter um nome único no catálogo, um destino (endereço base HTTPS da API), o nome do cabeçalho de autenticação, um prefixo opcional do valor nesse cabeçalho, o valor e uma descrição opcional.

#### Scenario: Admin cadastra um segredo
- **WHEN** um admin cadastra o segredo "OpenAI" com destino `https://api.openai.com`, cabeçalho `Authorization`, prefixo `Bearer ` e o valor da chave
- **THEN** o segredo passa a constar no catálogo e a criação é registrada na auditoria de gestão, sem o valor

#### Scenario: Nome duplicado é recusado
- **WHEN** um admin cadastra um segredo com um nome que já existe no catálogo
- **THEN** o portal recusa e informa o conflito

#### Scenario: Quem não é admin não gere o catálogo
- **WHEN** um editor ou um DB Manager que não é admin tenta abrir ou alterar o catálogo de segredos
- **THEN** o portal recusa com mensagem de permissão insuficiente

### Requirement: Destino válido e seguro
O portal SHALL aceitar como destino somente um endereço `https://` com host e, opcionalmente, porta e prefixo de caminho, e SHALL recusar destinos sem TLS, com credenciais embutidas no endereço, ou que apontem para o próprio host local, para endereços de rede privada ou de metadados de nuvem. Os destinos internos declarados na instalação são a exceção. O nome do cabeçalho SHALL ser um nome de cabeçalho HTTP válido.

#### Scenario: Destino sem TLS é recusado
- **WHEN** um admin informa o destino `http://api.exemplo.com`, que não foi declarado como interno
- **THEN** o portal recusa e informa que o destino precisa ser HTTPS

#### Scenario: Destino interno é recusado
- **WHEN** um admin informa o destino `https://127.0.0.1`, `https://10.0.0.5` ou `https://169.254.169.254`
- **THEN** o portal recusa e informa que destinos locais e de rede privada não são aceitos

#### Scenario: Endereço com credencial embutida é recusado
- **WHEN** um admin informa o destino `https://usuario:senha@api.exemplo.com`
- **THEN** o portal recusa o cadastro

### Requirement: Cadastro de destino interno declarado
Um destino em `http` ou em rede privada SHALL ser aceito somente se esquema, host e porta forem os de um destino interno declarado na instalação.

#### Scenario: Destino interno declarado é aceito
- **WHEN** a instalação declara `http://litellm.ia.svc.cluster.local:4000` e um admin informa `http://litellm.ia.svc.cluster.local:4000/v1`
- **THEN** o portal aceita o cadastro, e recusa o mesmo host em outra porta

### Requirement: Valor protegido em repouso e na interface
O portal SHALL guardar o valor do segredo cifrado e SHALL NOT exibi-lo, devolvê-lo em nenhuma tela ou resposta, nem gravá-lo em auditoria ou log depois de salvo. A interface SHALL indicar apenas que há um valor definido e quando ele foi trocado pela última vez.

#### Scenario: Valor não aparece depois de salvo
- **WHEN** um admin abre a edição de um segredo já cadastrado
- **THEN** o campo do valor aparece vazio, com a indicação de que há um valor definido, e nenhum trecho do valor é mostrado

#### Scenario: Valor fora da auditoria
- **WHEN** um segredo é criado ou tem o valor trocado
- **THEN** a entrada de auditoria traz o nome do segredo e a ação, sem o valor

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
