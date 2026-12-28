# syntax=docker/dockerfile:1
FROM python:3.13-slim
RUN useradd --system --create-home appuser
WORKDIR /app
COPY admin/requirements.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore --only-binary=:all: --require-hashes -r requirements.txt
# WHY: COPY keeps the file rights of a clone, and there it can be that only the owner may read.
COPY --chmod=755 admin/app.py scripts/dead_letters.py ./
COPY --chmod=755 admin/public public
USER appuser
# WHY: gunicorn's heartbeat file can block a worker when it is on the disk of a container.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "8", "--worker-tmp-dir", "/dev/shm", "--no-control-socket", "app:app"]
