# syntax=docker/dockerfile:1
FROM node:24-slim AS web-build
WORKDIR /app/web
RUN npm install -g pnpm@10.0.0
COPY web/package.json web/pnpm-lock.yaml* ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN rm -f .npmrc && pnpm exec tsc -p tsconfig.json && pnpm exec vite build

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpq5 \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml ./
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
COPY scripts ./scripts
COPY web/widget ./web/widget
COPY --from=web-build /app/web/dist ./web/dist
RUN test -f web/widget/widget.js
RUN pip install .
EXPOSE 8000
CMD ["sh", "scripts/entrypoint.sh"]
