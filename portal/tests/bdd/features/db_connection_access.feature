Feature: Acesso de sistemas às conexões do catálogo
  Como DB Manager
  Quero autorizar conexões do catálogo para sistemas, com alias e modo de acesso
  Para que cada sistema use só o banco que o dono ligou, no modo permitido
  # Fonte: specs/db-connection-access/spec.md (changes add-db-manager-role e permissoes-e-conversa-em-foco)

  Scenario: DB Manager autoriza conexão para um sistema
    Given um DB Manager, o sistema "x" de um editor e a conexão "Vendas prod" no catálogo
    When o DB Manager autoriza "Vendas prod" para o sistema "x" com alias "vendas" e modo "read_only"
    Then a conexão "Vendas prod" aparece disponível e inativa no sistema "x"
    And o agente do sistema "x" não recebe nenhuma conexão

  Scenario: Dono ativa a conexão
    Given um DB Manager, o sistema "x" de um editor e a conexão "Vendas prod" no catálogo
    When o DB Manager autoriza "Vendas prod" para o sistema "x" com alias "vendas" e modo "read_only"
    And o dono liga "Vendas prod" no sistema "x"
    Then o sistema "x" recebe a conexão com alias "vendas" no modo "read_only"

  Scenario: Dono não altera o modo
    Given um DB Manager, o sistema "x" de um editor e a conexão "Vendas prod" no catálogo
    When o DB Manager autoriza "Vendas prod" para o sistema "x" com alias "vendas" e modo "read_only"
    Then mudar o modo de "Vendas prod" no sistema "x" em nome do dono é recusado

  Scenario: Alias em uso é recusado
    Given um DB Manager, o sistema "x" de um editor e a conexão "Vendas prod" no catálogo
    When o DB Manager autoriza "Vendas prod" para o sistema "x" com alias "vendas" e modo "read_only"
    Then autorizar outra conexão com o alias "vendas" para o sistema "x" é recusado

  Scenario: Modo elevado
    Given um DB Manager, o sistema "x" de um editor e a conexão "Vendas prod" no catálogo
    When o DB Manager autoriza "Vendas prod" para o sistema "x" com alias "vendas" e modo "read_only"
    And o dono liga "Vendas prod" no sistema "x"
    And o DB Manager muda o modo de "Vendas prod" no sistema "x" para "read_write"
    Then o sistema "x" recebe a conexão com alias "vendas" no modo "read_write"

  Scenario: Alias preservado ao desligar
    Given um DB Manager, o sistema "x" de um editor e a conexão "Vendas prod" no catálogo
    When o DB Manager autoriza "Vendas prod" para o sistema "x" com alias "vendas" e modo "read_write"
    And o dono liga "Vendas prod" no sistema "x"
    And o dono desliga "Vendas prod" no sistema "x"
    And o dono liga "Vendas prod" no sistema "x"
    Then o sistema "x" recebe a conexão com alias "vendas" no modo "read_write"

  Scenario: Revogação de conexão ativa
    Given um DB Manager, o sistema "x" de um editor e a conexão "Vendas prod" no catálogo
    When o DB Manager autoriza "Vendas prod" para o sistema "x" com alias "vendas" e modo "read_write"
    And o dono liga "Vendas prod" no sistema "x"
    And o DB Manager revoga "Vendas prod" do sistema "x"
    Then o agente do sistema "x" não recebe nenhuma conexão
    And o painel de bancos do sistema "x" mostra que "vendas" foi revogada
