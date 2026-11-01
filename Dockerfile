# One image for the three live dashboards and news-alerts.
# Each compose service picks its entrypoint; see docker-compose.yml.
FROM python:3.15-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first, so code edits do not invalidate this layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY common/ common/
COPY alert-system/ alert-system/
COPY buildup-scanner/ buildup-scanner/
COPY option-chain-dashboard/ option-chain-dashboard/
COPY news-alerts/ news-alerts/

RUN useradd --create-home --uid 1000 trader && chown -R trader /app
USER trader

EXPOSE 8000 8001 9000
CMD ["python", "option-chain-dashboard/server.py"]
