# Build with the repository root as the context.
FROM node:26-alpine@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS web
WORKDIR /work
COPY frontend/package*.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY frontend/ ./
ENV VITE_STUDIO_WEB=1
RUN npm run build && find dist -type f -name '*.map' -delete

FROM python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS dependencies
COPY deploy/studio/requirements.lock /tmp/requirements.lock
RUN python -m venv --without-pip /opt/web \
    && python -m pip --python /opt/web install --no-cache-dir --disable-pip-version-check \
       --only-binary=:all: --require-hashes -r /tmp/requirements.lock \
    && python -m pip --python /opt/web check

FROM python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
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
# The builder may check out source files with a private umask. Keep the
# runtime assets root-owned and readable by the unprivileged service.
# COPY can also create the destination directory. X keeps it traversable.
COPY --from=web --chmod=u=rwX,go=rX /work/dist /srv/studio
COPY --chmod=u=rwX,go=rX LICENSE.txt VERSION /srv/
COPY --chmod=u=rwX,go=rX deploy/studio/third-party/basyx-python-sdk/ /srv/third-party/basyx-python-sdk/
COPY --chmod=u=rwX,go=rX backend/app/config.py backend/app/studio_identity.py backend/app/studio_web.py /srv/app/
COPY --chmod=u=rwX,go=rX backend/app/routers/studio.py /srv/app/routers/
COPY --chmod=u=rwX,go=rX backend/app/services/studio /srv/app/services/studio/
RUN touch app/__init__.py app/routers/__init__.py app/services/__init__.py
USER 10001:10001
# Check the actual factory import as the service user, without starting a
# listener, loading deployment secrets or contacting an identity provider.
RUN --network=none python -B -c "from app.studio_web import create_application; assert callable(create_application)"
EXPOSE 8443
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8443), timeout=3).close()"]
CMD ["uvicorn", "app.studio_web:create_application", "--factory", "--host", "0.0.0.0", "--port", "8443", "--ssl-keyfile", "/tls/tls.key", "--ssl-certfile", "/tls/tls.crt", "--no-access-log", "--no-proxy-headers", "--limit-concurrency", "256", "--timeout-keep-alive", "3", "--timeout-graceful-shutdown", "30"]
