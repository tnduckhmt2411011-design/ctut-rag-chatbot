FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_DEV=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

RUN pip install --no-cache-dir uv

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY rules ./rules

RUN uv sync --frozen --no-dev

RUN adduser --disabled-password --gecos "" --uid 1000 appuser \
    && mkdir -p /app/data/index /app/data/logs /home/appuser/.cache \
    && chown -R appuser:appuser /app/data /home/appuser

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "ctut_rag.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
