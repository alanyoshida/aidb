# Spec Delta

## ADDED Requirements

### Requirement: Configuração técnica da app restrita ao admin
O portal SHALL permitir somente a admins, em qualquer app: configurar o repositório git, seu token e suas branches, resolver conflitos com ele, escolher provedor e modelo de LLM, revogar o acesso ao LLM, controlar a rede e os domínios, ver o código gerado, a auditoria e o uso de tokens, excluir versões do histórico, arquivar e excluir a app.

#### Scenario: Admin configura app de outra pessoa
- **WHEN** um admin abre uma app da qual não é dono
- **THEN** tem acesso a toda a configuração técnica dela

#### Scenario: Dono não vê a configuração técnica
- **WHEN** um editor que não é admin abre uma app da qual é dono
- **THEN** a tela não oferece nenhuma dessas ações nem mostra seus dados

#### Scenario: DB Manager não ganha configuração técnica
- **WHEN** um editor com a capacidade de DB Manager abre uma app da qual é dono
- **THEN** a tela não oferece a configuração técnica

### Requirement: Ações do dono da app
O portal SHALL permitir ao dono de uma app, e a admins: conversar com o agente, mudar nome e capa, criar e restaurar versões, ligar e desligar bancos e APIs externas autorizados, guardar ou descartar alterações não salvas, enviar para aprovação, implantar versões de uma app só implantação e fazer pedidos ao administrador.

#### Scenario: Dono usa as ações do dia a dia
- **WHEN** um editor abre uma app da qual é dono
- **THEN** consegue conversar, ligar um banco autorizado, restaurar uma versão e enviar para aprovação

#### Scenario: Membro de grupo não gerencia
- **WHEN** um usuário com acesso à app só por grupo tenta uma dessas ações
- **THEN** o portal recusa com mensagem de permissão insuficiente

### Requirement: Permissão conferida além da tela
Toda ação de gestão de uma app SHALL ter a permissão de quem a pede conferida no momento em que é executada, independentemente do que a tela ofereceu. Uma ação sem permissão SHALL ser recusada sem efeito, e a falta de identificação de quem pede SHALL ser tratada como falta de permissão. Operações automáticas do próprio portal SHALL continuar funcionando sem uma pessoa.

#### Scenario: Permissão perdida com a tela aberta
- **WHEN** um admin deixa de ser admin com os ajustes técnicos de uma app abertos e aciona o arquivamento
- **THEN** o portal recusa e a app continua ativa

#### Scenario: Ação técnica pedida pelo dono
- **WHEN** um pedido para mudar a rede de uma app chega em nome do dono, que não é admin
- **THEN** o portal recusa e a configuração não muda

#### Scenario: Envio automático continua
- **WHEN** uma execução do agente pedida pelo dono termina numa app com repositório ativo
- **THEN** a versão é registrada e enviada ao repositório sem exigir permissão de admin
