# master-key Specification

## Purpose
Define como a chave mestra do portal (`APPAIFORGE_SECRET_KEY`) é usada: uma chave derivada por uso, chaves anteriores que continuam lendo o que já existe, e a troca da chave sem perda de segredos.

## Requirements

### Requirement: Chave própria por uso
O portal SHALL derivar da chave mestra uma chave distinta para cada uso — a cifra dos segredos guardados e a assinatura do token de inferência — com uma derivação que leve um contexto próprio do uso. O portal SHALL NOT usar a chave mestra diretamente para cifrar ou assinar, e a chave de um uso SHALL NOT servir ao outro.

#### Scenario: Chaves diferentes para a mesma chave mestra
- **WHEN** as chaves da cifra de segredos e do token de inferência são derivadas da mesma chave mestra
- **THEN** as duas são diferentes entre si e diferentes da chave mestra

#### Scenario: Chave do token não decifra segredo
- **WHEN** a chave do token de inferência é usada para decifrar um segredo guardado
- **THEN** a decifragem falha

#### Scenario: Chave da cifra não assina token
- **WHEN** um token de inferência é assinado com a chave da cifra de segredos
- **THEN** o portal o recusa

### Requirement: Segredos anteriores à mudança continuam legíveis
Depois de atualizado, o portal SHALL ler os segredos cifrados pelo esquema de chave das versões anteriores, sem nenhuma configuração nova nem comando do operador. Todo segredo gravado depois da atualização SHALL usar a chave derivada, nunca o esquema anterior.

#### Scenario: Segredo antigo lido depois da atualização
- **GIVEN** um segredo cifrado por uma versão anterior do portal
- **WHEN** o portal atualizado, com a mesma chave mestra e sem variáveis novas, lê esse segredo
- **THEN** o valor original é devolvido

#### Scenario: Segredo novo fora do esquema anterior
- **WHEN** o portal atualizado grava um segredo
- **THEN** a chave do esquema anterior não o decifra

### Requirement: Tokens de inferência anteriores à mudança continuam válidos
Depois de atualizado, o portal SHALL aceitar o token de inferência que um container recebeu de uma versão anterior, enquanto a versão do token do sistema for a vigente. Todo token emitido depois da atualização SHALL ser assinado com a chave derivada.

#### Scenario: Container criado antes da atualização
- **GIVEN** um sistema cujo container recebeu o token de inferência de uma versão anterior do portal
- **WHEN** o agente chama o broker depois da atualização
- **THEN** o token é aceito

#### Scenario: Token anterior revogado continua recusado
- **GIVEN** um token de inferência de uma versão anterior do portal
- **WHEN** o acesso de inferência do sistema é revogado
- **THEN** o token é recusado

### Requirement: Chaves anteriores leem, a atual escreve
O portal SHALL aceitar uma lista de chaves mestras anteriores em `APPAIFORGE_SECRET_KEY_PREVIOUS`. Com ela, o portal SHALL decifrar segredos e validar tokens de inferência feitos com qualquer chave da lista, e SHALL cifrar e assinar somente com a chave atual. Sem a chave anterior na lista, o que foi feito com ela SHALL ser recusado.

#### Scenario: Segredo lido depois da troca de chave
- **GIVEN** um segredo cifrado com a chave mestra A
- **WHEN** o portal sobe com a chave B como atual e A como anterior
- **THEN** o segredo é lido normalmente

#### Scenario: Escrita só com a chave atual
- **GIVEN** o portal com a chave B como atual e A como anterior
- **WHEN** um segredo é gravado
- **THEN** ele é legível por um portal que tem só a chave B

#### Scenario: Agente em execução atravessa a troca de chave
- **GIVEN** um container com o token de inferência emitido sob a chave A
- **WHEN** o portal sobe com a chave B como atual e A como anterior
- **THEN** o token continua aceito

#### Scenario: Chave anterior removida
- **GIVEN** um segredo e um token de inferência feitos com a chave A
- **WHEN** o portal sobe só com a chave B
- **THEN** o segredo não é decifrado e o token é recusado

### Requirement: Recifrar os segredos com a chave atual
O portal SHALL oferecer um comando de linha de comando que recifra com a chave atual todo valor que o banco guarda cifrado e que ainda dependa de uma chave anterior ou do esquema anterior. O comando SHALL ser idempotente, SHALL NOT alterar valores que já estão na chave atual, e SHALL oferecer um modo de simulação que só informa quantos valores seriam recifrados. Depois de o comando terminar sem erro, o portal SHALL ler todos os segredos tendo apenas a chave atual.

#### Scenario: Recifra depois da troca de chave
- **GIVEN** segredos cifrados com a chave A e o portal com B como atual e A como anterior
- **WHEN** o operador roda o comando de recifra e depois remove A das chaves anteriores
- **THEN** todos os segredos continuam legíveis

#### Scenario: Recifra tira os segredos do esquema anterior
- **GIVEN** segredos cifrados por uma versão anterior do portal
- **WHEN** o operador roda o comando de recifra e depois desliga a leitura do esquema anterior
- **THEN** todos os segredos continuam legíveis

#### Scenario: Segunda execução não muda nada
- **WHEN** o comando de recifra roda duas vezes seguidas
- **THEN** a segunda execução informa zero valores recifrados e não altera o banco

#### Scenario: Simulação
- **WHEN** o operador roda o comando de recifra em modo de simulação
- **THEN** o comando informa quantos valores seriam recifrados e o banco fica como estava

### Requirement: Valor ilegível não é perdido nem escondido
Quando nenhuma chave do chaveiro decifra um valor, o comando de recifra SHALL deixá-lo como está, SHALL continuar com os demais, SHALL informar em que tabela e coluna ele está sem exibir valor algum, e SHALL terminar com código de erro.

#### Scenario: Chave anterior faltando no chaveiro
- **GIVEN** um segredo cifrado com uma chave que não está entre a atual e as anteriores
- **WHEN** o operador roda o comando de recifra
- **THEN** o segredo permanece inalterado, os demais são recifrados, a saída aponta a tabela e a coluna do valor ilegível e o comando termina com erro

### Requirement: Encerrar o esquema anterior
O portal SHALL permitir desligar a leitura do esquema de chave anterior por `APPAIFORGE_SECRET_KEY_ACCEPT_LEGACY=false`. Desligada, o portal SHALL recusar segredos e tokens de inferência do esquema anterior. O padrão SHALL ser aceitar.

#### Scenario: Esquema anterior desligado
- **GIVEN** `APPAIFORGE_SECRET_KEY_ACCEPT_LEGACY=false`
- **WHEN** o portal recebe um token de inferência do esquema anterior ou lê um segredo cifrado por ele
- **THEN** o token é recusado e o segredo não é decifrado

### Requirement: Chaveiro configurável no compose e no chart
O compose de produção e o chart Helm SHALL entregar ao portal as chaves anteriores e a opção de aceitar o esquema anterior. No chart, as chaves anteriores SHALL vir do Secret do portal e SHALL ser opcionais, de modo que um Secret externo sem elas não impeça o portal de subir.

#### Scenario: Secret externo sem chaves anteriores
- **GIVEN** um Secret externo criado antes desta mudança, sem a chave `secretKeyPrevious`
- **WHEN** o chart é atualizado
- **THEN** o portal sobe normalmente, sem chaves anteriores
