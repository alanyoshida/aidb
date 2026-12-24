## ADDED Requirements

### Requirement: Borda do chart descarta cabeçalhos com nome alternativo
O Traefik instalado pelo chart MUST descartar, em todos os entrypoints, os cabeçalhos de requisição cujo nome tem `_`, `.` ou outro caractere que não seja letra, número ou `-`, para que nenhum seja lido pela app como um cabeçalho que a borda preenche. O operador MUST poder voltar ao comportamento anterior por valor do chart.

#### Scenario: Instalação padrão
- **WHEN** o chart é renderizado com os valores padrão
- **THEN** o Traefik recebe `--global.aliasHeadersStrategy=delete`

#### Scenario: Valores de produção e do piloto
- **WHEN** o chart é renderizado com os valores de produção ou com os do Traefik do piloto
- **THEN** o Traefik recebe a mesma opção

#### Scenario: Operador precisa desses cabeçalhos
- **WHEN** o chart é renderizado com `traefik.global.aliasHeadersStrategy=keep`
- **THEN** o Traefik recebe `--global.aliasHeadersStrategy=keep`
