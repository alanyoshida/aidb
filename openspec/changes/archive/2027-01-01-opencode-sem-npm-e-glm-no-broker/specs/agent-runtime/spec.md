## ADDED Requirements

### Requirement: Conversa não dispara instalação de pacotes
Abrir uma conversa SHALL NOT fazer o agente instalar pacotes por conta própria. O agente SHALL continuar podendo instalar pacotes para a app.

#### Scenario: Primeira conversa no OpenCode
- **WHEN** a primeira conversa de um sistema com OpenCode é aberta, com o npm alcançável
- **THEN** nenhum pacote é instalado na configuração do agente, e o processador volta ao repouso

#### Scenario: Comandos do OpenSpec continuam disponíveis
- **WHEN** o container inicia ou reinicia
- **THEN** os comandos do OpenSpec do workspace estão expostos ao agente
