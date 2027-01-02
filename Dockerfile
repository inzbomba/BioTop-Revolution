FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    BIOTOP_PUBLIC_MODE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libgl1 \
    libglib2.0-0 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 biotop \
    && useradd --uid 10001 --gid 10001 --home-dir /app --shell /usr/sbin/nologin biotop

WORKDIR /app

COPY pyproject.toml requirements.txt requirements-speed.txt LICENSE README.md ./
COPY main.py ./
COPY biotopo/ ./biotopo/
COPY docs/ ./docs/

RUN pip install --no-cache-dir -r requirements.txt \
    && { pip install --no-cache-dir -r requirements.txt -r requirements-speed.txt || echo "numba was not installed: BioTop works, the check is slower"; } \
    && pip install --no-cache-dir --no-deps . \
    && mkdir -p /app/workspace/outputs /app/workspace/ai_references /app/workspace/ai_inbox /app/workspace/sessions \
    && chown -R biotop:biotop /app

USER 10001:10001

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3)" || exit 1

CMD ["python", "main.py", "--host", "0.0.0.0", "--port", "8080"]
