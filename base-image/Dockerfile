# Imagem base dos containers de sistema do AIDB (ADR 0003).
# Python 3.12 + uv + opencode (pinado) + MCP server de Postgres + supervisor PID 1.
# Base por digest: a tag muda de conteúdo sem aviso. Ao trocar, confira o novo digest com
# `docker buildx imagetools inspect python:3.12-slim`.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76

ARG OPENCODE_VERSION=1.19.5
# digest do opencode-linux-x64.tar.gz na release do GitHub; troque junto com a versão
ARG OPENCODE_SHA256=588310a336fa3b9df36b3f0225b26f679d453efaad0cf3d66c3651ef3ec1647a
ARG MCP_POSTGRES_VERSION=0.6.2
# Node 22 mais recente e o npm 11, que traz tar, glob, minimatch, pacote e sigstore sem os CVEs
# altos e críticos do npm 10 embutido no Node (change fix-trivy-high-critical, D1).
ENV NODE_VERSION=22.23.5
# de https://nodejs.org/dist/v<versão>/SHASUMS256.txt; troque junto com a versão
ARG NODE_SHA256=cdeb8670a0c81f51b4dc4ac61919f9b1ad917b304bf8221eb939570663d240f8
ARG NPM_VERSION=11.21.3
# o npm mais novo ainda embute o tar 7.5.22, com falhas altas já corrigidas nesta versão
ARG NPM_TAR_VERSION=7.5.24

# node é necessário para os MCP servers (npx); default-libmysqlclient-dev
# + pkg-config para o build do pacote python mysqlclient; libseccomp2/-dev
# para o pyseccomp do supervisor (etapa 2 do confinamento, ADR em curso)
# `apt-get upgrade`: as correções de segurança do Debian publicadas depois da imagem python
# (change fix-trivy-high-critical, D2).
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends \
        curl xz-utils ca-certificates git bash procps \
        default-libmysqlclient-dev pkg-config gcc \
        libseccomp2 libseccomp-dev \
    && rm -rf /var/lib/apt/lists/* \
    && curl -fsSL -o /tmp/node.tar.xz "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz" \
    && echo "${NODE_SHA256}  /tmp/node.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 \
    && rm /tmp/node.tar.xz \
    && npm install -g --no-fund --no-audit "npm@${NPM_VERSION}" \
    && cd /tmp && npm pack --silent "tar@${NPM_TAR_VERSION}" \
    && tar -xzf "tar-${NPM_TAR_VERSION}.tgz" -C /usr/local/lib/node_modules/npm/node_modules/tar --strip-components=1 \
    && rm "tar-${NPM_TAR_VERSION}.tgz" && npm --version \
    && npm cache clean --force

# opencode em versão pinada (ADR 0004), direto da release e conferido por hash: o instalador oficial
# (`curl | bash`) executaria como root o que o site servisse no dia do build. Fica fora de /root,
# inacessível ao usuário não-root que a imagem passa a ter como padrão (ADR 0018).
RUN curl -fsSL -o /tmp/opencode.tar.gz \
        "https://github.com/anomalyco/opencode/releases/download/v${OPENCODE_VERSION}/opencode-linux-x64.tar.gz" \
    && echo "${OPENCODE_SHA256}  /tmp/opencode.tar.gz" | sha256sum -c - \
    && mkdir -p /opt/opencode/bin \
    && tar -xzf /tmp/opencode.tar.gz -C /opt/opencode/bin \
    && rm /tmp/opencode.tar.gz \
    && ln -sf /opt/opencode/bin/opencode /usr/local/bin/opencode

# CLI do OpenSpec em versão pinada (change add-openspec-to-system-container, D1): o agente
# usa os comandos /opsx-* no workspace sem depender de rede em runtime — o registry npm
# não está na allowlist do proxy de saída. Telemetria e checagem de versão nova desligadas
# (fariam acesso de rede bloqueado a cada execução).
ARG OPENSPEC_VERSION=1.15.0
RUN npm install -g --no-fund --no-audit "@fission-ai/openspec@${OPENSPEC_VERSION}" \
    && npm cache clean --force
ENV OPENSPEC_TELEMETRY=0 \
    OPENSPEC_NO_UPDATE_CHECK=1 \
    OPENSPEC_NO_ANIMATION=1

# uv para rodar a app gerada com deps próprias
RUN pip install --no-cache-dir uv==0.13.7

# pyseccomp para o filtro de syscalls do supervisor (etapa 2 do confinamento)
RUN pip install --no-cache-dir pyseccomp==0.1.2

# MCP server de leitura do AIDB + deps (mcp/sqlglot/asyncpg no python do sistema).
# Versões pinadas (achado real: "mcp" sem teto resolveu pra 2.x numa imagem já
# publicada, que renomeou FastMCP->MCPServer e quebra o import do gated-mcp em
# runtime — ver base-image/claude-code-shim e design.md da change
# add-claude-code-agent-profile). As demais ficam pinadas pela mesma razão:
# build determinístico, sem resolver uma versão nova e não validada a cada build.
COPY gated-mcp /opt/gated-mcp
RUN pip install --no-cache-dir \
        mcp==1.30.0 \
        sqlglot==30.30.0 \
        asyncpg==0.32.0 \
        aiomysql==0.3.2 \
        mysqlclient==2.3.0 \
        google-cloud-bigquery==3.47.0 \
        sqlalchemy-bigquery==1.17.3

# Proxy de gate de banco no data plane (etapa 4 do confinamento, change
# db-proxy-gate-data-plane): sqlglot/asyncpg/aiomysql já vêm da linha acima;
# httpx é só para o pedido de aprovação ao portal (task 2.3/4.1). cryptography é do gateway de saída
# (conversa selada com o portal); já vinha como dependência indireta, e aqui fica com a versão fixa.
COPY dbproxy /opt/dbproxy
RUN pip install --no-cache-dir httpx==0.28.1 cryptography==51.0.1

# Proxy HTTP(S) de saída (change agent-https-forward-proxy, etapa 5): só
# stdlib (asyncio), nenhuma dependência nova.
COPY httpproxy /opt/httpproxy
# Gateway de saída para segredos externos (change gateway-de-segredos-externos): roda no sidecar
# `<slug>-apigw`, com o httpx e a cryptography já instalados acima; nunca no container do sistema.
COPY apigateway /opt/apigateway

# supervisor como PID 1
COPY afsupervisor /opt/afsupervisor/afsupervisor
ENV PYTHONPATH=/opt/afsupervisor
ENV APP_PORT=8080

# Usuário não-root padrão da imagem (ADR 0018, identidade de execução
# reduzida — spec container-lifecycle): o modo de execução reduzido sobe o
# container com este usuário; o modo antigo (sistemas criados antes desta
# mudança) sobrescreve com `user="root"` explícito no provisionamento, sem
# exigir migração do dono do workspace existente. HOME fica numa camada
# gravável da própria imagem — rootfs somente-leitura é etapa futura do
# roadmap (docs/roadmap-confinamento-do-agente.md, etapa 2).
RUN groupadd --gid 1000 agent \
    && useradd --uid 1000 --gid agent --home-dir /home/agent --create-home --shell /bin/bash agent \
    && chown -R agent:agent /opt/opencode /home/agent
ENV HOME=/home/agent
USER agent

# workspaces ficam em /workspace (bind do portal); entrypoint é o supervisor
WORKDIR /workspace
CMD ["python", "-m", "afsupervisor"]
