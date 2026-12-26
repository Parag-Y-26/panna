# Stage 1: Build Vite/React/TypeScript frontend
FROM node:22-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: FastAPI runtime serving API, WebSockets, and compiled SPA
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FRONTEND_DIST_DIR=/app/frontend/dist \
    PORT=8000

WORKDIR /app/backend
RUN groupadd --system panna && useradd --system --gid panna --create-home panna

COPY backend/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock

COPY backend/config.py backend/main.py backend/sarvam_client.py backend/schemas.py backend/story_engine.py ./
COPY --from=frontend-builder /app/frontend/dist /app/frontend/dist

RUN chown -R panna:panna /app
USER panna

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os, urllib.request; port = os.getenv('PORT', '8000'); urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health', timeout=3)"

# Single-worker only: StoryEngine, rate_limiter, and active_stt_proxies are in-memory.
# Do not add --workers > 1 until that state is externalized (e.g. Redis/DB).
# FORWARDED_ALLOW_IPS must list the reverse-proxy CIDR(s) so uvicorn resolves the real
# client IP from X-Forwarded-For. On Render, render.yaml sets it to the private proxy ranges
# (10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.1); local Docker defaults to 127.0.0.1.
# Never set it to '*' — that would let any client spoof its IP and bypass per-IP limits.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips=\"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
