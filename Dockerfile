FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_NO_DEV=1 \
    UV_LINK_MODE=copy \
    HF_HOME="/home/appuser/.cache/huggingface" \
    PORT="8000" \
    PATH="/app/.venv/bin:$PATH"

RUN pip install --no-cache-dir uv

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY rules ./rules

RUN uv sync --frozen --no-dev

RUN adduser --disabled-password --gecos "" --uid 1000 appuser \
    && mkdir -p /app/data/index /app/data/logs /home/appuser/.cache/huggingface \
    && chown -R appuser:appuser /app/data /home/appuser

USER appuser

ARG PRELOAD_HF_MODELS=0
RUN if [ "$PRELOAD_HF_MODELS" = "1" ]; then \
        python -c "from sentence_transformers import CrossEncoder, SentenceTransformer; SentenceTransformer('intfloat/multilingual-e5-small', device='cpu'); CrossEncoder('cross-encoder/mmarco-mMiniLMv2-L12-H384-v1', device='cpu')"; \
    fi

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD python -c "import os, urllib.request; port = os.environ.get('PORT') or '8000'; urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=3)" || exit 1

CMD ["sh", "-c", "exec uvicorn ctut_rag.api.main:app --host 0.0.0.0 --port \"${PORT:-8000}\" --workers 1"]
