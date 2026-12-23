## ADDED Requirements

### Requirement: App gerada não alcança a API do agente no modo sandboxed
No modo `sandboxed`, o supervisor SHALL subir a app gerada com uma regra de rede que nega conexão TCP às portas da API do agente do sistema, sem restringir as demais portas nem o acesso da app a arquivos. Quando a regra não pode ser instalada por erro, a app SHALL NOT subir sem ela.

#### Scenario: App não conecta à porta do harness
- **WHEN** a app gerada de um sistema `sandboxed`, ou um processo filho dela, tenta abrir conexão TCP para a porta do harness ou para a porta interna do agente, em loopback ou em qualquer outro endereço
- **THEN** a tentativa falha por permissão negada

#### Scenario: Demais conexões da app seguem funcionando
- **WHEN** a app gerada de um sistema `sandboxed` abre conexão TCP para qualquer outra porta, como a do proxy de banco
- **THEN** a conexão é estabelecida normalmente

#### Scenario: App não lê o ambiente dos outros processos do container
- **WHEN** a app gerada de um sistema `sandboxed` tenta ler pelo `/proc` o ambiente do supervisor ou do agente
- **THEN** a leitura é negada

#### Scenario: Falha ao instalar a regra não sobe a app desprotegida
- **WHEN** a instalação da regra de rede da app falha por erro num sistema `sandboxed`
- **THEN** a app não sobe e a tentativa é repetida, com a falha registrada

#### Scenario: Host sem direitos de rede no Landlock
- **WHEN** o kernel do host suporta Landlock sem direitos de rede
- **THEN** a app sobe sem a regra e o supervisor registra o aviso, como já ocorre com o confinamento de rede do agente

#### Scenario: Outros modos de execução não mudam
- **WHEN** o sistema está em modo `legacy` ou `reduced`
- **THEN** a app gerada sobe como antes, sem regra de rede
