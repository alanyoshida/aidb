## Why

O Traefik repassa às apps cabeçalhos com `_` ou `.` no nome. Servidores que seguem a convenção CGI
(WSGI, PHP) leem `X_AIDB_Identity` como `X-AIDB-Identity`, que só o portal deve preencher. As apps
do padrão da plataforma (NiceGUI) não fazem essa conversão, e a identidade é um JWT assinado e curto.
Descartar esses cabeçalhos na borda dá a mesma garantia a uma app em outro servidor.

## What Changes

- O chart instala o Traefik com `global.aliasHeadersStrategy: delete`: a borda descarta todo cabeçalho
  de requisição com caractere que não seja letra, número ou `-` no nome.
- Quem precisar de um cabeçalho assim volta ao comportamento anterior com
  `traefik.global.aliasHeadersStrategy: keep`.

## Capabilities

### New Capabilities

### Modified Capabilities

- `portal-installation`: a borda do chart descarta cabeçalhos com nome alternativo.

## Impact

Só o chart e a documentação. Um cliente que envie a uma app um cabeçalho como `My_Token` deixa de ser
atendido por ele. Nenhum cabeçalho da plataforma tem esse formato. O compose não muda.
