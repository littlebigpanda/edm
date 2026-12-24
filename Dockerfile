FROM --platform=linux/amd64 node:24.16.0-bookworm-slim@sha256:ca520832af80fa37a57c14077ed0fcdd83b5aefccc356059fdc3a9a05b78ae1f AS web
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY web ./web
COPY scripts/build_web.mjs scripts/vue_component_build.mjs ./scripts/
RUN node scripts/build_web.mjs

FROM --platform=linux/amd64 mcr.microsoft.com/dotnet/sdk:10.0.405@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17 AS dwg
WORKDIR /build
ENV DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
COPY deployment/dwg/ ./
RUN dotnet restore Ruite.Dwg.csproj --locked-mode -p:SelfContained=true --source https://api.nuget.org/v3/index.json && \
    dotnet publish Ruite.Dwg.csproj --no-restore -c Release -r linux-x64 --self-contained true -o /dwg && \
    test -x /dwg/Ruite.Dwg && test -s /dwg/ACadSharp-LICENSE.txt && test -s /dwg/THIRD-PARTY-NOTICES.TXT

FROM --platform=linux/amd64 postgres:17.11-bookworm@sha256:66aafa11cf15800a3c94763f7e11d1e7b2e37e5e84bc4ce027cb6e1e4bfaf4df AS pgtools
FROM --platform=linux/amd64 python:3.12.14-slim-bookworm@sha256:1aaa65a85fda306ffb8b910824d4e93bdce61e212c7e87168123ea3073b41a1a
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglu1-mesa libxrender1 libxext6 libsm6 libfontconfig1 fonts-noto-cjk libldap-2.5-0 libgssapi-krb5-2 libreadline8 libxml2 liblz4-1 libzstd1 poppler-utils tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-sim && rm -rf /var/lib/apt/lists/*
COPY --from=pgtools /usr/lib/postgresql/17/bin/pg_dump /usr/local/bin/pg_dump
COPY --from=pgtools /usr/lib/postgresql/17/bin/pg_restore /usr/local/bin/pg_restore
COPY --from=pgtools /usr/lib/postgresql/17/bin/createdb /usr/local/bin/createdb
COPY --from=pgtools /usr/lib/postgresql/17/bin/psql /usr/local/bin/psql
COPY --from=pgtools /usr/lib/x86_64-linux-gnu/libpq.so.5* /usr/lib/x86_64-linux-gnu/
COPY --from=dwg /dwg /opt/ruite-dwg
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock && useradd --uid 10001 --create-home edm && mkdir /data && chown edm:edm /data
COPY edm ./edm
COPY manage.py ./
COPY scripts ./scripts
COPY docs ./docs
COPY deployment ./deployment
COPY --from=web /build/web/dist ./web/dist
COPY web/src ./web/src
COPY web/tsconfig.json ./web/tsconfig.json
COPY package.json package-lock.json Dockerfile compose.yaml README.md AGENT.md AGENTS.md ./
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 EDM_RUNTIME=/data EDM_BIND=0.0.0.0
USER 10001:10001
EXPOSE 8000
CMD ["python","scripts/serve.py"]
