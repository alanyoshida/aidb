## ADDED Requirements

### Requirement: Cabeçalhos de segurança nas respostas das apps
A borda SHALL acrescentar a toda resposta de `/apps/<slug>` os cabeçalhos que impedem o navegador de adivinhar o tipo do conteúdo, de abrir a app em moldura de outro site e de enviar o endereço completo a outros sites, nos dois drivers e nos dois modos de roteamento, qualquer que seja a resposta da app.

#### Scenario: Resposta da app sem os cabeçalhos
- **WHEN** a app gerada responde sem definir esses cabeçalhos
- **THEN** a resposta que chega ao navegador os contém
