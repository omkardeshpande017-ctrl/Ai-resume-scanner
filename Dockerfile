FROM node:24-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
ENV VITE_API_URL=/api
RUN npm run build

FROM python:3.12-slim
WORKDIR /app/backend
COPY backend/requirements.txt /tmp/requirements.txt
# The app uses local TF-IDF and does not import sentence-transformers.
RUN sed '/^sentence-transformers==/d' /tmp/requirements.txt > /tmp/runtime-requirements.txt \
    && pip install --no-cache-dir -r /tmp/runtime-requirements.txt
RUN useradd --system --create-home scanner && mkdir uploads && chown scanner uploads
COPY backend/app ./app
COPY --from=frontend /app/frontend/dist ./static
USER scanner
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
