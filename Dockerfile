# syntax=docker/dockerfile:1.7
# Production container for AutoSafety Intelligence FastAPI backend (Railway)
# - CPU-only FastEmbed (BAAI/bge-base-en-v1.5 + Qdrant/bm25 pre-cached)
# - Microsoft Presidio + spaCy en_core_web_sm pre-installed via uv.lock
# - .env and data artifacts excluded via .dockerignore

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    FASTEMBED_CACHE_PATH=/app/.fastembed_cache \
    PATH="/app/.venv/bin:${PATH}"

# Install minimal system libs required by onnxruntime / psycopg
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Copy uv binary from official Astral image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

WORKDIR /app

# 1. Install locked production dependencies first for optimal layer caching
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 2. Copy application source and install local packages (src/rag + src/ingestion)
COPY src/ ./src/
RUN uv sync --frozen --no-dev

# 3. Pre-warm spaCy en_core_web_sm and CPU FastEmbed models so Railway cold boots are fast
RUN mkdir -p "${FASTEMBED_CACHE_PATH}" && \
    python -c "import spacy; spacy.load('en_core_web_sm'); print('spaCy en_core_web_sm verified')" && \
    python -c "from fastembed import TextEmbedding, SparseTextEmbedding; \
        TextEmbedding(model_name='BAAI/bge-base-en-v1.5'); \
        SparseTextEmbedding(model_name='Qdrant/bm25'); \
        print('FastEmbed CPU models cached')"

# 4. Run as non-root user
RUN useradd --create-home --shell /bin/bash appuser && \
    chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=45s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${PORT:-8000}/health" || exit 1

CMD ["sh", "-c", "exec uvicorn rag.api.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
