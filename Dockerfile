FROM node:24-alpine AS frontend
WORKDIR /build
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim AS backend
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_COMPILE=1
RUN python -m venv /opt/venv
COPY backend/ /app/backend/
RUN /opt/venv/bin/pip install --timeout 45 --retries 5 -c /app/backend/constraints.txt /app/backend

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 BENCH_DATA_DIR=/app/data PYTHONPATH=/app/backend PATH="/opt/venv/bin:$PATH"
WORKDIR /app
# 官方镜像默认使用 HTTPS；保留 APT 签名与包摘要验证，暂时断线允许重试。
RUN sed -i 's|http://deb.debian.org/|https://deb.debian.org/|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=3 update \
    && apt-get -o Acquire::Retries=3 install -y --no-install-recommends fonts-dejavu-core fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 bench && mkdir -p /app/data && chown bench:bench /app/data
COPY --from=backend /opt/venv /opt/venv
COPY backend/ /app/backend/
COPY packs/ /app/packs/
COPY --from=frontend /build/dist /app/frontend/dist
ARG CHECKUP_SOURCE_SHA256=unknown
LABEL org.modelcheckup.source-sha256=$CHECKUP_SOURCE_SHA256
USER bench
EXPOSE 8789
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8789/api/status', timeout=3)"
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8789", "--no-access-log"]
