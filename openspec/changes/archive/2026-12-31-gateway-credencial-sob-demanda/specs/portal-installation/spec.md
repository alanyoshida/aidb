## REMOVED Requirements

### Requirement: Token do gateway de segredos obrigatório no compose de produção
**Reason**: O gateway passou a se identificar com uma chave própria do sistema, derivada da chave mestra. O token global só serve aos gateways criados por versões anteriores.
**Migration**: Mantenha `APPAIFORGE_API_GATEWAY_SERVICE_TOKEN` durante a atualização e retire-o quando todos os gateways tiverem sido trocados (`docs/operacao.md`). Instalações novas não o definem.
