FROM python:3.14-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/browsers SCRIPY_DATABASE=/app/data/scripy.sqlite3 \
    HOME=/tmp XDG_CONFIG_HOME=/tmp/.config XDG_CACHE_HOME=/tmp/.cache
WORKDIR /app
COPY requirements.lock ./
RUN python -m pip install --no-cache-dir -r requirements.lock \
    && python -m playwright install --with-deps chromium \
    && groupadd --gid 10001 scripy && useradd --uid 10001 --gid 10001 --create-home scripy \
    && mkdir -p /app/data && chown scripy:scripy /app/data \
    && chmod -R a+rX /opt/browsers
COPY scripy_core.py scripy_documents.py scripy_security.py ./
COPY scripy_server ./scripy_server
COPY web ./web
COPY tools/backup.py ./tools/backup.py
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "scripy_server.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-access-log", "--limit-concurrency", "100", "--timeout-graceful-shutdown", "30"]
