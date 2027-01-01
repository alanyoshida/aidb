## ADDED Requirements

### Requirement: Lista de destinos do proxy fora do spec do Pod
O driver Kubernetes SHALL entregar ao proxy de saída a lista de destinos por um objeto do cluster montado, só para leitura, apenas no container do proxy, e SHALL atualizá-lo sem recriar o Pod. Ao retirar destinos, a política de rede SHALL ser aplicada antes da lista. Um Pod cujo proxy ainda recebe a lista pelo ambiente SHALL ser recriado pela reconciliação.

#### Scenario: Troca mantém o Pod
- **WHEN** um admin muda a lista de domínios, o modo restrito ou o acesso à internet
- **THEN** o Pod e todos os containers dele continuam os mesmos

#### Scenario: Agente não alcança a lista
- **WHEN** o spec do Pod de um sistema é inspecionado
- **THEN** só o container do proxy tem a lista montada

#### Scenario: Falha no meio da troca
- **WHEN** a API do cluster falha ao gravar a lista nova
- **THEN** a passada seguinte da reconciliação grava a lista atual, sem recriar o Pod

#### Scenario: Pod de versão anterior
- **WHEN** a reconciliação encontra um Pod criado por uma versão que passava a lista pelo ambiente
- **THEN** ela o recria com a lista montada
