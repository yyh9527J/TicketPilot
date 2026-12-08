#!/bin/sh
set -e

# The image starts empty; SQLite and uploads live on local disk.
mkdir -p ./data
mkdir -p "${TP_UPLOAD_DIR:-./uploads}"

echo "[entrypoint] applying database migrations"
alembic upgrade head

# Demo deployments (TP_ENV=dev) seed the sample tenants once; the seed script
# itself skips when data already exists. Production never seeds demo accounts.
if [ "${TP_ENV:-dev}" != "prod" ] && [ "${TP_SEED_DEMO:-1}" = "1" ]; then
  echo "[entrypoint] seeding demo data (idempotent)"
  python scripts/seed_demo.py
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
