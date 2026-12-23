# Spec Delta

## ADDED Requirements

### Requirement: Configuração do repositório remoto pelo admin
O portal SHALL permitir que um admin configure, na seção "Git e branches" dos ajustes técnicos do sistema, o endereço SSH do repositório remoto, a branch de trabalho (padrão `homolog`) e a branch de destino (padrão `main`). Sistemas sem repositório configurado SHALL continuar funcionando como antes.

#### Scenario: Seção visível para o admin
- **WHEN** um admin abre os ajustes técnicos do sistema
- **THEN** a seção Git e branches aparece junto das demais

#### Scenario: Seção ausente para o dono
- **WHEN** o dono que não é admin abre a página do sistema
- **THEN** endereço, chave, token e branches do repositório não aparecem

#### Scenario: Branches com valor padrão
- **WHEN** o admin informa apenas o endereço do repositório
- **THEN** a branch de trabalho fica `homolog` e a de destino fica `main`

#### Scenario: Sistema sem repositório
- **WHEN** um sistema não tem repositório remoto configurado
- **THEN** checkpoints, restauração e chat funcionam sem nenhuma tentativa de envio

#### Scenario: Endereço que não é SSH
- **WHEN** o admin informa um endereço que não é um endereço git por SSH
- **THEN** o portal recusa a configuração explicando o formato aceito

#### Scenario: Configuração anterior preservada
- **WHEN** um sistema cujo repositório foi configurado pelo dono passa a esta versão do portal
- **THEN** envios e sincronizações continuam sem nova configuração

### Requirement: Envio para aprovação por ação explícita
O portal SHALL abrir um merge request da branch de trabalho para a branch de destino somente quando o dono do sistema ou um admin aciona "Enviar para aprovação", usando o token de API do sistema, e SHALL exibir o endereço do merge request. Havendo envio pendente, SHALL tentar concluí-lo antes. Sem token configurado, ou com o token recusado, SHALL exibir o endereço de criação já preenchido com as duas branches.

#### Scenario: Envio para aprovação
- **WHEN** o editor aciona "Enviar para aprovação" com todos os checkpoints enviados
- **THEN** existe no remoto um merge request da branch de trabalho para a branch de destino e a tela mostra "Aguardando aprovação" com o link

#### Scenario: Nenhum merge request automático
- **WHEN** checkpoints são enviados ao remoto sem que ninguém acione "Enviar para aprovação"
- **THEN** nenhum merge request é aberto

#### Scenario: Merge request já aberto
- **WHEN** alguém aciona "Enviar para aprovação" e já existe merge request aberto entre as duas branches
- **THEN** o portal mostra o endereço do merge request existente em vez de abrir outro

#### Scenario: Envio sem token
- **WHEN** o editor aciona "Enviar para aprovação" num sistema sem token de API
- **THEN** o portal mostra o endereço de criação do merge request já preenchido com as duas branches, e nada é aberto no remoto

#### Scenario: Envio pendente concluído antes
- **WHEN** há checkpoints ainda não enviados, o remoto está acessível e o editor aciona "Enviar para aprovação"
- **THEN** os checkpoints são enviados e o merge request é aberto

#### Scenario: Remoto fora do ar
- **WHEN** há checkpoints ainda não enviados e o remoto está inacessível
- **THEN** nada é aberto e o portal informa que o GitLab não respondeu e que as versões estão guardadas

#### Scenario: Sistema divergente
- **WHEN** o sistema está divergente
- **THEN** o portal não oferece o envio ao dono e informa que um administrador precisa resolver

### Requirement: Publicação em linguagem do dia a dia
O painel "Sua app" SHALL mostrar a publicação sem termos de git, num destes estados: ainda não disponível, pedido enviado ao administrador, versões novas prontas para enviar, aguardando aprovação, aprovado, nada novo a enviar, ou um administrador precisa resolver. Endereço do repositório, branches e chaves SHALL NOT aparecer nele.

#### Scenario: Git não configurado
- **WHEN** o dono abre uma app sem repositório ativo
- **THEN** o painel mostra "Publicação ainda não disponível", explica que as versões ficam guardadas e oferece "Pedir ao administrador"

#### Scenario: Versões novas
- **WHEN** a app tem duas versões criadas depois do último envio para aprovação
- **THEN** o painel informa que há 2 versões novas e oferece "Enviar para aprovação"

#### Scenario: Conflito com o repositório
- **WHEN** a app está divergente
- **THEN** o painel informa que um administrador precisa resolver, que a conversa continua funcionando, e oferece "Avisar o administrador"

### Requirement: Acompanhamento da aprovação
Num sistema com token de API, o portal SHALL consultar o merge request aberto pelo envio e mostrar se ele aguarda aprovação, foi aprovado ou foi fechado sem aprovação, com a data do envio. Com o GitLab fora do ar, SHALL mostrar o último estado conhecido e quando foi consultado. A consulta SHALL NOT atrasar a abertura da tela.

#### Scenario: Merge request aceito
- **WHEN** o merge request do último envio é mergeado no GitLab e o dono abre a app
- **THEN** o painel passa a mostrar "Aprovado"

#### Scenario: Versão nova com aprovação pendente
- **WHEN** uma versão é criada enquanto o merge request aguarda aprovação
- **THEN** o painel informa que ela entra no mesmo pedido

#### Scenario: Merge request fechado
- **WHEN** o merge request é fechado sem merge
- **THEN** o painel informa que o envio não foi aprovado, com o link, e permite enviar de novo

#### Scenario: GitLab fora do ar
- **WHEN** a consulta ao GitLab falha
- **THEN** o painel mantém o último estado e mostra a hora da última consulta

## MODIFIED Requirements

### Requirement: Chave de implantação por sistema
O portal SHALL gerar um par de chaves SSH exclusivo para cada sistema, exibir a chave pública para cadastro no repositório remoto e guardar a chave privada cifrada, sem jamais exibi-la.

#### Scenario: Chave pública disponível para cópia
- **WHEN** o admin abre a seção Git e branches de um sistema
- **THEN** vê a chave pública do sistema e consegue copiá-la

#### Scenario: Chaves diferentes por sistema
- **WHEN** dois sistemas têm repositório configurado
- **THEN** cada um exibe uma chave pública diferente

#### Scenario: Chave privada nunca exibida
- **WHEN** qualquer usuário, inclusive admin, consulta a configuração do repositório
- **THEN** a chave privada não aparece em nenhuma tela, resposta ou registro de auditoria

#### Scenario: Gerar nova chave
- **WHEN** o admin pede uma nova chave para o sistema
- **THEN** o portal passa a usar um par novo, exibe a nova chave pública e a anterior deixa de ser usada

### Requirement: Token de API do GitLab por sistema
O portal SHALL permitir que um admin cadastre, troque e remova um token de API do GitLab para o sistema, opcional, guardado cifrado e nunca exibido de volta, e SHALL permitir testar se o token alcança o projeto do repositório configurado. O endereço da API SHALL ser derivado do host do repositório, com possibilidade de informar outro.

#### Scenario: Token cadastrado
- **WHEN** o admin cadastra um token de API para o sistema
- **THEN** o portal confirma o cadastro e, em consultas posteriores, informa apenas que há um token configurado, sem exibi-lo

#### Scenario: Token testado
- **WHEN** o admin testa o token cadastrado
- **THEN** o portal informa se o token alcança o projeto do repositório e tem permissão para abrir merge request, sem alterar nada no remoto

#### Scenario: Token inválido
- **WHEN** o token cadastrado é recusado pelo GitLab
- **THEN** o teste informa que o token foi recusado, e a solicitação de promoção passa a mostrar o endereço de criação preenchido

#### Scenario: Endereço da API derivado do repositório
- **WHEN** o repositório é `git@gitlab.exemplo.com:time/app.git` e o admin não informa endereço de API
- **THEN** o portal usa `https://gitlab.exemplo.com` como endereço da API

### Requirement: Identidade do servidor remoto confirmada
O portal SHALL apresentar a impressão digital da chave do servidor remoto para confirmação de um admin antes do primeiro uso, e SHALL recusar qualquer operação quando o servidor apresentar chave diferente da confirmada.

#### Scenario: Confirmação no primeiro uso
- **WHEN** o admin testa a conexão com um servidor ainda não confirmado
- **THEN** o portal mostra a impressão digital da chave do servidor e só prossegue depois da confirmação

#### Scenario: Chave do servidor mudou
- **WHEN** o servidor passa a apresentar chave diferente da confirmada
- **THEN** o portal não envia nem recebe nada, marca o repositório em erro e explica que a identidade do servidor mudou

### Requirement: Teste de conexão
O portal SHALL permitir que um admin teste o acesso ao repositório remoto com a chave do sistema, informando sucesso ou o motivo da falha, sem alterar o repositório remoto nem o workspace.

#### Scenario: Chave ainda não cadastrada no remoto
- **WHEN** o admin testa a conexão antes de cadastrar a chave pública no repositório remoto
- **THEN** o portal informa que o acesso foi negado e orienta a cadastrar a chave

#### Scenario: Conexão válida
- **WHEN** a chave está cadastrada com permissão de escrita e o admin testa a conexão
- **THEN** o portal informa sucesso e nada é alterado no remoto nem no workspace

### Requirement: Vínculo inicial com o repositório remoto
Ao ativar o repositório de um sistema, o portal SHALL publicar o histórico de checkpoints existente na branch de trabalho quando ela ainda não existir, e SHALL recusar o vínculo quando a branch de trabalho remota tiver histórico sem relação com o do sistema.

#### Scenario: Repositório remoto vazio
- **WHEN** o admin ativa o repositório apontando para um remoto sem a branch de trabalho
- **THEN** a branch de trabalho é criada no remoto com os checkpoints do sistema

#### Scenario: Branch de trabalho com histórico não relacionado
- **WHEN** a branch de trabalho já existe no remoto com histórico que não compartilha origem com o do sistema
- **THEN** o portal recusa o vínculo, explica o motivo e não altera o remoto nem o workspace

### Requirement: Falha de envio não invalida o checkpoint
Quando o envio ao remoto falha, o portal SHALL manter o checkpoint e o resultado da execução, marcar o repositório como "envio pendente" com o motivo, tentar de novo no checkpoint seguinte e oferecer ao admin o reenvio sob demanda.

#### Scenario: Remoto fora do ar
- **WHEN** uma execução termina com sucesso e o servidor remoto está inacessível
- **THEN** a execução é concluída normalmente, o checkpoint existe no histórico e a seção Git e branches mostra "envio pendente" com o motivo

#### Scenario: Reenvio no checkpoint seguinte
- **WHEN** existe envio pendente e um novo checkpoint é criado com o remoto acessível
- **THEN** os dois checkpoints chegam ao remoto e o estado deixa de ser pendente

#### Scenario: Reenvio sob demanda
- **WHEN** o admin aciona "Enviar agora" com envio pendente e o remoto acessível
- **THEN** os checkpoints pendentes chegam ao remoto

### Requirement: Sincronização antes de cada execução
Antes de iniciar uma execução do agente num sistema com repositório ativo, o portal SHALL trazer para o workspace os commits novos da branch de trabalho remota e registrar o resultado como um checkpoint de origem remota. A indisponibilidade do remoto SHALL NOT impedir a execução.

#### Scenario: Merge request de humano chega ao workspace
- **WHEN** um merge request é mergeado na branch de trabalho remota e depois o editor envia um pedido no chat
- **THEN** a execução parte de um workspace que já contém as alterações mergeadas e a app reflete essas alterações

#### Scenario: Sincronização registrada no histórico
- **WHEN** a sincronização traz commits do remoto
- **THEN** o histórico de checkpoints mostra um ponto identificado como vindo do repositório remoto, restaurável como os demais

#### Scenario: Remoto inacessível antes da execução
- **WHEN** o remoto está inacessível quando o editor envia um pedido
- **THEN** a execução acontece sobre o estado local e o repositório fica marcado com o motivo da falha

#### Scenario: Sincronização sob demanda
- **WHEN** o admin aciona "Sincronizar agora" sem execução em andamento
- **THEN** o portal traz os commits novos da branch de trabalho e atualiza a app

### Requirement: Workspace estável durante a execução
O portal SHALL NOT alterar o workspace por sincronização enquanto uma execução do agente estiver em andamento naquele sistema.

#### Scenario: Merge remoto durante a execução
- **WHEN** um merge request é mergeado na branch de trabalho remota enquanto o agente está executando
- **THEN** os arquivos do workspace não mudam por causa disso até a execução terminar

#### Scenario: Sincronizar agora durante a execução
- **WHEN** o admin aciona "Sincronizar agora" com uma execução em andamento
- **THEN** o portal recusa a ação informando que há execução em andamento

### Requirement: Trabalho não salvo decidido pelo editor antes de sincronizar
Quando o workspace tem alterações ainda sem checkpoint e a branch de trabalho remota tem commits a trazer, o portal SHALL NOT sincronizar nem iniciar a execução do agente, e SHALL pedir na própria conversa, a quem gerencia o sistema, que guarde essas alterações numa versão ou as descarte. O portal SHALL NOT guardar nem descartar por conta própria.

#### Scenario: Execução bloqueada por sobras de execução interrompida
- **WHEN** uma execução interrompida deixou arquivos alterados sem checkpoint, o remoto tem commits novos e o editor envia um pedido no chat
- **THEN** o agente não é acionado, o workspace não muda, e a conversa mostra o aviso com "Guardar" e "Descartar" e devolve o pedido ao campo de mensagem

#### Scenario: Aviso sobrevive ao recarregamento
- **WHEN** o editor recarrega a página com a decisão pendente
- **THEN** a conversa continua a mostrar o aviso com as duas escolhas

#### Scenario: Editor salva e continua
- **WHEN** o editor escolhe "Guardar"
- **THEN** as alterações viram um checkpoint, a sincronização acontece e o próximo pedido no chat é executado

#### Scenario: Editor descarta e continua
- **WHEN** o editor escolhe "Descartar" e confirma
- **THEN** o workspace volta ao último checkpoint, a sincronização acontece e o próximo pedido no chat é executado

#### Scenario: Sem commits a trazer, nada é bloqueado
- **WHEN** há alterações sem checkpoint e a branch de trabalho remota não tem commits novos
- **THEN** a execução acontece normalmente, como num sistema sem repositório

#### Scenario: Sincronizar agora com alterações não salvas
- **WHEN** o admin aciona "Sincronizar agora" com alterações sem checkpoint e commits a trazer
- **THEN** o portal não sincroniza e apresenta a mesma escolha entre guardar e descartar

### Requirement: Estado divergente em caso de conflito
Quando os commits vindos do remoto conflitam com checkpoints locais ainda não enviados, o portal SHALL deixar o workspace no estado local, marcar o sistema como "divergente", listar os arquivos em conflito e suspender os envios até a resolução. O chat SHALL continuar disponível.

#### Scenario: Conflito detectado
- **WHEN** um merge feito no remoto durante uma execução altera as mesmas linhas que a execução alterou
- **THEN** o checkpoint local é mantido, o workspace não contém marcas de conflito, a seção Git e branches mostra "divergente" com a lista de arquivos em conflito, e o dono vê que um administrador precisa resolver, com a ação de avisá-lo

#### Scenario: Envios suspensos
- **WHEN** o sistema está divergente e um novo checkpoint é criado
- **THEN** o checkpoint é registrado localmente e nada é enviado ao remoto

#### Scenario: Alterações sem conflito são combinadas
- **WHEN** o remoto e o local têm commits novos que alteram arquivos ou trechos diferentes
- **THEN** o portal combina os dois sem intervenção, envia o resultado e o sistema não fica divergente

### Requirement: Resolução de divergência por ação explícita
O portal SHALL levar o conflito para os arquivos do workspace somente por ação explícita de um admin, e SHALL concluir a resolução no checkpoint seguinte apenas quando nenhum arquivo em conflito ainda contiver marcas de conflito.

#### Scenario: Conflito levado ao workspace
- **WHEN** o admin aciona "Resolver no workspace" num sistema divergente
- **THEN** os arquivos em conflito passam a conter as duas versões marcadas, para o agente ou o editor resolverem pelo chat

#### Scenario: Resolução concluída
- **WHEN** os arquivos em conflito já não contêm marcas e um checkpoint é criado
- **THEN** o histórico local e o remoto são unidos, o resultado é enviado e o sistema deixa de estar divergente

#### Scenario: Resolução incompleta
- **WHEN** um checkpoint é criado e algum arquivo em conflito ainda contém marcas
- **THEN** o sistema continua divergente, nada é enviado e o portal indica quais arquivos faltam resolver

#### Scenario: Desistir da resolução
- **WHEN** o admin cancela a resolução em andamento
- **THEN** o workspace volta ao estado local anterior à ação e o sistema continua divergente

### Requirement: Adotar a versão do remoto num sistema divergente
O portal SHALL permitir que um admin adote, num sistema divergente, a versão da branch de trabalho remota, mediante confirmação que liste os checkpoints locais não enviados. Após a ação, o workspace SHALL refletir o remoto, os checkpoints deixados de lado SHALL continuar restauráveis e nada SHALL ser alterado no repositório remoto.

#### Scenario: Remoto adotado
- **WHEN** o admin confirma "Adotar a versão do remoto" num sistema divergente
- **THEN** o workspace passa a ter o conteúdo da branch de trabalho remota, a app reflete esse conteúdo e o sistema deixa de estar divergente

#### Scenario: Confirmação mostra o que fica de lado
- **WHEN** o admin aciona "Adotar a versão do remoto"
- **THEN** o portal lista os checkpoints locais não enviados e só prossegue depois da confirmação

#### Scenario: Checkpoint deixado de lado continua restaurável
- **WHEN** o editor restaura, depois da adoção, um checkpoint local que não tinha sido enviado
- **THEN** o workspace volta ao estado daquele checkpoint, como um checkpoint novo sobre a versão do remoto

#### Scenario: Remoto não é alterado
- **WHEN** a versão do remoto é adotada
- **THEN** nenhum commit é enviado, removido ou substituído na branch de trabalho remota

#### Scenario: Ação indisponível fora da divergência
- **WHEN** o sistema não está divergente
- **THEN** a ação "Adotar a versão do remoto" não é oferecida

### Requirement: Definição de pipeline protegida
O portal SHALL NOT enviar ao repositório remoto alterações originadas no workspace no arquivo `.gitlab-ci.yml` da raiz do repositório, e SHALL informar aos admins, na auditoria do sistema, quando uma alteração desse tipo for deixada de fora.

#### Scenario: Agente cria o arquivo de pipeline
- **WHEN** o agente cria `.gitlab-ci.yml` na raiz do workspace e a execução termina com sucesso
- **THEN** o checkpoint enviado ao remoto não contém esse arquivo e o portal avisa que ele foi deixado de fora

#### Scenario: Agente altera arquivo de pipeline vindo do remoto
- **WHEN** `.gitlab-ci.yml` chegou ao workspace pela sincronização e o agente o altera
- **THEN** o checkpoint enviado mantém a versão do repositório e o portal avisa que a alteração foi deixada de fora

### Requirement: Estado do repositório visível e auditado
O portal SHALL exibir ao admin, na seção Git e branches, o estado atual do vínculo — sincronizado, envio pendente, divergente ou erro, com o motivo — e SHALL registrar na auditoria do sistema a configuração, a troca de chave, o cadastro e a remoção do token de API, os envios, as sincronizações, as divergências e os envios para aprovação.

#### Scenario: Estado sincronizado
- **WHEN** todos os checkpoints foram enviados e não há commits novos no remoto
- **THEN** a seção Git e branches mostra o estado sincronizado e o último commit enviado

#### Scenario: Ações aparecem na auditoria
- **WHEN** um admin configura o repositório e cadastra o token de API, e depois o dono envia para aprovação
- **THEN** a seção Auditoria do sistema mostra as três ações com autor e momento, sem o valor do token

### Requirement: Desvincular o repositório remoto
O portal SHALL permitir que um admin desative o vínculo com o repositório remoto, interrompendo envios e sincronizações sem alterar o workspace, o histórico de checkpoints nem o repositório remoto.

#### Scenario: Vínculo desativado
- **WHEN** o admin desativa o repositório remoto de um sistema
- **THEN** os checkpoints seguintes não são enviados e o conteúdo já publicado no remoto permanece intacto

## REMOVED Requirements

### Requirement: Configuração do repositório remoto por sistema
**Reason**: A configuração do repositório passa do dono para o admin.
**Migration**: Repositórios já configurados continuam funcionando sem ação. Ver "Configuração do repositório remoto pelo admin".

### Requirement: Solicitação de promoção por ação explícita
**Reason**: A ação muda de nome e passa a concluir o envio pendente antes de abrir o merge request.
**Migration**: O merge request continua entre as mesmas branches. Ver "Envio para aprovação por ação explícita".
