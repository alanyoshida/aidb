## MODIFIED Requirements

### Requirement: Portal de produção exige endereço público em https
Um portal com papel `production` MUST recusar subir quando `APPAIFORGE_PUBLIC_BASE_URL` não começa com `https://`, e o chart MUST recusar renderizar nessa condição. `APPAIFORGE_ALLOW_INSECURE_PUBLIC_URL` MUST liberar a subida com um aviso no log, para ambiente de teste. No chart, a mesma exceção MUST ser a opção `auth.allowInsecurePublicUrl`, desligada por padrão, que MUST NOT dispensar as outras travas de produção.

#### Scenario: Produção em http
- **WHEN** um portal de produção sobe com endereço público em `http://`
- **THEN** o boot falha com uma mensagem que cita o https

#### Scenario: Desenvolvimento em http
- **WHEN** um portal com papel `development` sobe com endereço público em `http://`
- **THEN** ele sobe normalmente

#### Scenario: Exceção explícita no chart
- **WHEN** o chart é renderizado com papel de produção, endereço em `http://` e `auth.allowInsecurePublicUrl=true`
- **THEN** a renderização funciona e o portal recebe `APPAIFORGE_ALLOW_INSECURE_PUBLIC_URL`
