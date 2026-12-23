## Context

O Landlock de rede decide por porta, sem olhar o endereço, e só confere TCP.

## Decisions

- **D1. Broker e DNS pelo proxy de saída.** Liberar uma porta ao agente libera essa porta em qualquer
  host. O proxy já confere host e porta e resolve os nomes; o broker fica sempre na lista dele.
- **D2. Separação de origem pelo kernel, sem senha nos listeners.** App e agente rodam com o mesmo
  usuário e no mesmo namespace de rede: uma senha entregue a um poderia vazar para o outro. A regra de
  portas é herdada pelos filhos e não pode ser desfeita. Vale só no modo `sandboxed`.
- **D3. Secret escrito sem leitura.** O portal substitui o Secret inteiro. Quem cria Pods no namespace
  já podia montar qualquer Secret dele, então a permissão nova não amplia o alcance do portal.
- **D4. Filtro próprio do Docker.** Um filtro só por rota ainda deixaria criar container privilegiado.
  Este confere o corpo do pedido por lista do que se aceita e o remonta. Limite: entre a checagem da
  pasta e a montagem, quem controla o portal poderia trocá-la por um link.
- **D5. O id da sessão não muda na troca do token**, porque as telas abertas o guardam. O hash do token
  fica em colunas próprias.
- **D6. Sem limite de CPU no chart**: ele atrasaria o portal com o nó ocioso.
- **D7. Sem política de conteúdo nas apps geradas**: cada uma carrega recursos diferentes.
- **D8. Saída pelo IdP sem redirecionar o formulário.** O navegador aplica `form-action` a toda a cadeia
  de redirecionamentos de um formulário. A rota de saída devolve uma página que navega até o IdP.
