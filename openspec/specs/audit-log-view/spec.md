# audit-log-view Specification

## Purpose
Define como o portal exibe os registros de auditoria: como um log denso, pesquisável e rolável, para que um evento seja encontrado sem ler a lista inteira e sem que a página cresça com o número de registros.

## Requirements

### Requirement: Registros em formato de log
O portal SHALL exibir cada registro de auditoria em uma linha de log, em fonte monoespaçada, com horário, etiqueta do tipo (a ação ou a decisão), descrição e autor ou origem, nesta ordem, com os mais recentes primeiro. Cada linha SHALL ter uma marca lateral que distingue a gravidade (por exemplo, decisão bloqueada, aprovada ou neutra), e a gravidade SHALL também constar no texto da etiqueta, nunca só na cor. O texto SHALL manter contraste legível nos temas do portal.

#### Scenario: Decisão do gate como linha de log
- **WHEN** o gate bloqueia um comando SQL do sistema
- **THEN** a seção Auditoria mostra uma linha com o horário, a etiqueta "bloqueada", o comando e a origem e o autor, com a marca lateral de gravidade alta

#### Scenario: Ação de gestão como linha de log
- **WHEN** o dono renomeia o sistema
- **THEN** a seção Auditoria mostra uma linha com o horário, a ação, o recurso e o autor

#### Scenario: Registro mais recente em cima
- **WHEN** a lista tem registros de horários diferentes
- **THEN** o mais recente aparece na primeira linha

### Requirement: Área rolável com busca visível
A lista de registros SHALL ficar numa área de altura limitada com rolagem vertical, de modo que a página não cresça com o número de registros, e o título e a caixa de busca SHALL permanecer fora da rolagem, sempre visíveis. A área SHALL ser alcançável e rolável pelo teclado. Uma atualização automática da lista SHALL preservar a posição de rolagem do usuário.

#### Scenario: Muitos registros
- **WHEN** o sistema tem 300 registros de auditoria
- **THEN** a lista ocupa uma área de altura fixa com barra de rolagem e a página não se alonga

#### Scenario: Atualização automática com a lista rolada
- **WHEN** o usuário rolou a lista para baixo e um novo registro chega
- **THEN** o novo registro entra na lista e a posição de rolagem do usuário não volta ao topo

#### Scenario: Rolagem pelo teclado
- **WHEN** o usuário foca a área da lista e usa as setas ou Page Down
- **THEN** a lista rola

### Requirement: Busca nos registros
O portal SHALL oferecer uma caixa de busca que filtra as linhas exibidas pelo texto, sem diferenciar maiúsculas de minúsculas, exigindo que todos os termos digitados apareçam na linha (horário, etiqueta, descrição, autor ou origem). O portal SHALL mostrar quantas linhas correspondem do total carregado e, sem correspondência, uma mensagem dizendo que nada foi encontrado; limpar a busca SHALL restaurar a lista inteira. A busca SHALL continuar aplicada quando a lista se atualiza.

#### Scenario: Buscar por termo
- **WHEN** o usuário digita "bloqueada" na busca do Gate de destrutivas
- **THEN** só as linhas com esse termo permanecem e o contador mostra quantas são do total

#### Scenario: Vários termos
- **WHEN** o usuário digita "DELETE clientes"
- **THEN** só as linhas que contêm as duas palavras permanecem

#### Scenario: Busca sem resultado
- **WHEN** nenhum registro contém o texto digitado
- **THEN** o portal informa que nada foi encontrado e o contador mostra zero

#### Scenario: Limpar a busca
- **WHEN** o usuário limpa a caixa de busca
- **THEN** a lista volta a mostrar todos os registros carregados

### Requirement: Limite de registros carregados
O portal SHALL carregar até 500 registros de ações de gestão e 200 decisões do gate por lista e SHALL informar, junto à lista, quantos registros estão carregados e, quando o limite foi atingido, que podem existir registros mais antigos.

#### Scenario: Limite atingido
- **WHEN** a lista de ações de gestão chega a 500 registros
- **THEN** o portal informa que os 500 mais recentes são mostrados

### Requirement: Mesma exibição nas telas de auditoria
O Gate de destrutivas e as Ações de gestão da seção Auditoria do sistema e a Auditoria de gestão da Administração SHALL usar a mesma exibição em formato de log, com rolagem e busca. A auditoria de gestão da Administração SHALL manter seus filtros de autor, recurso e ação, que se aplicam antes da busca.

#### Scenario: Auditoria de gestão com filtro e busca
- **WHEN** o admin filtra por recurso "system" e busca por "rename"
- **THEN** a lista mostra só as ações de recurso sistema que contêm "rename"
