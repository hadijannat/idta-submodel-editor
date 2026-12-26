# Build with the repository root as the context.
FROM node:26-alpine@sha256:e71ac5e964b9201072425d59d2e876359efa25dc96bb1768cb73295728d6e4ea AS web
WORKDIR /work
COPY frontend/package*.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/ ./
ENV VITE_STUDIO_WEB=1
RUN npm run build && find dist -type f -name '*.map' -delete

FROM python:3.14-slim@sha256:5b3879b6f3cb77e712644d50262d05a7c146b7312d784a18eff7ff5462e77033 AS dependencies
COPY deploy/studio/requirements.lock /tmp/requirements.lock
RUN python -m venv --without-pip /opt/web \
    && python -m pip --python /opt/web install --no-cache-dir --disable-pip-version-check \
       --only-binary=:all: --require-hashes -r /tmp/requirements.lock \
    && python -m pip --python /opt/web check

FROM python:3.14-slim@sha256:5b3879b6f3cb77e712644d50262d05a7c146b7312d784a18eff7ff5462e77033
ARG REVISION
LABEL org.opencontainers.image.title="Supplier Studio Web" \
      org.opencontainers.image.source="https://github.com/hadijannat/idta-submodel-editor" \
      org.opencontainers.image.revision=${REVISION} \
      org.opencontainers.image.licenses="MPL-2.0"
# Packaging stays in the build stage. The service has a read-only filesystem
# and no use for a global installer, its bootstrap wheel or bundled launchers.
RUN python -m pip --disable-pip-version-check uninstall -y pip \
    && python -c "import ensurepip, pathlib, shutil; shutil.rmtree(pathlib.Path(ensurepip.__file__).parent)" \
    && python -c "import importlib.util as u; assert not u.find_spec('pip') and not u.find_spec('ensurepip')"
WORKDIR /srv
ENV PATH="/opt/web/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    ENV=production OIDC_ENABLED=true STUDIO_STATIC_DIR=/srv/studio
COPY --from=dependencies /opt/web /opt/web
COPY --from=web /work/dist /srv/studio
COPY LICENSE.txt VERSION /srv/
COPY deploy/studio/third-party/basyx-python-sdk/ /srv/third-party/basyx-python-sdk/
COPY backend/app/config.py backend/app/studio_identity.py backend/app/studio_web.py /srv/app/
COPY backend/app/routers/studio.py /srv/app/routers/
COPY backend/app/services/studio /srv/app/services/studio/
RUN touch app/__init__.py app/routers/__init__.py app/services/__init__.py
USER 10001:10001
EXPOSE 8443
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8443), timeout=3).close()"]
CMD ["uvicorn", "app.studio_web:create_application", "--factory", "--host", "0.0.0.0", "--port", "8443", "--ssl-keyfile", "/tls/tls.key", "--ssl-certfile", "/tls/tls.crt", "--no-access-log", "--no-proxy-headers", "--limit-concurrency", "256", "--timeout-keep-alive", "3", "--timeout-graceful-shutdown", "30"]
