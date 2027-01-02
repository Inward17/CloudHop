# Cloudhop in one container: the API, the background job, the dashboard and the homepage, served from one address
# (sign-in cookies stay first-party). Settings come from the environment; nothing secret is built into the image.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATABASE_PATH=/data/cloudhop.db

WORKDIR /app/backend
# Dependencies only, at the exact versions and hashes in the lockfile, in their own layer. The app itself is not
# pip-installed: it finds its templates and the frontend next to its own files.
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock && rm requirements.lock

COPY backend/cloudhop ./cloudhop
COPY backend/templates ./templates
COPY frontend/public /app/frontend/public

# Runs as an unprivileged user; the SQLite database lives on the /data volume.
RUN useradd --system --uid 10001 --home-dir /app cloudhop && mkdir -p /data && chown cloudhop /data
USER cloudhop
VOLUME ["/data"]

EXPOSE 8787
# Fails when the database or the background job stops working, not only when the process is gone. A late job is fine here.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/api/health/container', timeout=4)"
CMD ["python", "-m", "uvicorn", "cloudhop.main:app", "--host", "0.0.0.0", "--port", "8787"]
