## 1. Confinamento

- [x] 1.1 Ampliar o filtro de syscalls e limitar a rede do agente a TCP comum
- [x] 1.2 Tirar broker e DNS das portas do agente e mantê-los pelo proxy
- [x] 1.3 Negar à app as portas do agente no sidecar de banco e reduzir o ambiente dela

## 2. Portal

- [x] 2.1 Secret por sistema no driver Kubernetes, com a permissão no chart
- [x] 2.2 Cabeçalhos nas rotas das apps e política de conteúdo no portal
- [x] 2.3 Troca periódica do token de sessão, com migração
- [x] 2.4 Mascaramento de segredos aninhados na auditoria

## 3. Instalação e publicação

- [x] 3.1 Filtro do socket do Docker nos composes
- [x] 3.2 Base por digest, binários por hash e assinatura das imagens
- [x] 3.3 Recursos no chart e entrypoint interno do Traefik do piloto em loopback
- [x] 3.4 Segredos dos stacks de teste sorteados

## 4. Verificação e documentação

- [x] 4.1 Suítes unitária, de integração e E2E
- [x] 4.2 Documentação
