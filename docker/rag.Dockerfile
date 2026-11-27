FROM ghcr.io/astral-sh/uv:0.12.19 AS uv
FROM python:3.14-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src \
    PATH="/app/.venv/bin:$PATH" UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md /app/
RUN uv sync --locked --no-dev --no-install-project
COPY src /app/src
COPY scripts/rag.py scripts/bootstrap_rag.py /app/scripts/
COPY scripts/sql/001_rag.sql /app/scripts/sql/001_rag.sql
CMD ["python", "scripts/bootstrap_rag.py"]
