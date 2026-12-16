FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /usr/local/bin/uv

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/services/app/src \
    PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache --no-python-downloads \
    && useradd --create-home shop

COPY alembic.ini ./
COPY services/app/src/ services/app/src/
COPY docker-entrypoint.sh ./
USER shop
EXPOSE 8000
CMD ["sh", "docker-entrypoint.sh"]
