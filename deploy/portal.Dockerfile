# Base por digest: a tag muda de conteúdo sem aviso (ver base-image/Dockerfile).
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

# openssh-client: o portal fala com o repositório remoto de cada sistema por SSH (change
# add-system-git-remote); o container do sistema nunca recebe a chave.
# `apt-get upgrade`: as correções de segurança do Debian publicadas depois da imagem python
# (change fix-trivy-high-critical, D2).
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends git openssh-client \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependências exatamente as do uv.lock (build determinístico). Antes, `pip install ./portal`
# resolvia a versão mais nova de cada dependência a cada build — achado real: a imagem passou a
# vir com NiceGUI 4.0 enquanto o lock (e os testes locais) usam 3.18, quebrando os menus de
# seleção na UI. Mesmo pino de uv da base-image.
# `--no-deps`: o lock já traz o fecho completo, e sem isso o pip resolveria de novo as dependências
# de cada pacote — reinstalando o `orjson`, que o pyproject exclui de propósito (`tool.uv`).
COPY portal/pyproject.toml portal/uv.lock /app/portal/
RUN pip install --no-cache-dir uv==0.13.7 \
    && cd /app/portal \
    && uv export --frozen --no-dev --no-emit-project -o /tmp/requirements.txt \
    && pip install --no-cache-dir --no-deps -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY portal/appaiforge /app/portal/appaiforge
COPY portal/alembic.ini /app/portal/alembic.ini
COPY portal/migrations /app/portal/migrations

RUN pip install --no-cache-dir --no-deps ./portal

# afsupervisor.sandbox.landlock_abi(): sonda de confinamento (etapa 2,
# capability agent-sandbox) usada em provisioning.decide_execution_mode() na
# criação de um sistema. Só essa função é usada daqui — build_seccomp_filter
# importa pyseccomp sob demanda, então esta imagem não precisa de
# libseccomp2/pyseccomp (o portal nunca instala um filtro seccomp nela
# mesma, só nos containers de sistema).
COPY base-image/afsupervisor /app/base-image/afsupervisor
ENV PYTHONPATH=/app/base-image

EXPOSE 8080
CMD ["uvicorn", "appaiforge.main:app", "--host", "0.0.0.0", "--port", "8080"]
