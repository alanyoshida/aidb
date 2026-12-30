## ADDED Requirements

### Requirement: Aviso de registro indisponível só onde há gateway
Ao subir sem o token de serviço do gateway, o portal SHALL avisar no log que o registro das chamadas será recusado quando o driver de provisionamento oferece o gateway, e SHALL NOT emitir esse aviso quando o driver não o oferece.

#### Scenario: Driver com gateway e sem token
- **WHEN** o portal sobe com o driver Docker e sem `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN`
- **THEN** o log avisa que o registro das chamadas será recusado

#### Scenario: Driver sem gateway
- **WHEN** o portal sobe com o driver Kubernetes e sem `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN`
- **THEN** o log não traz esse aviso

#### Scenario: Token definido
- **WHEN** o portal sobe com o token definido
- **THEN** o log não traz esse aviso
