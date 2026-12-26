# Build from the repository root:
#   docker build -f backend/Dockerfile -t twiggy-genie-api .
#   docker run -p 8000:8000 --env-file backend/.env twiggy-genie-api
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    WEB_CONCURRENCY=1

WORKDIR /app/backend

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy only what runs. This keeps backend/.env, .venv and local databases out of the image.
COPY backend/app ./app
COPY twiggy_genie_v1 /app/twiggy_genie_v1

RUN useradd --create-home --uid 10001 twiggy && chown -R twiggy:twiggy /app
USER twiggy

EXPOSE ${PORT:-8000}

# One worker: the order simulator, live tracking and cart locks live in memory.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
