# syntax=docker/dockerfile:1
# WHY: no USER here. On Linux only root can read a mounted file that only its owner may read.
FROM python:3.13-slim
WORKDIR /app
RUN --mount=type=bind,source=uv.lock,target=/tmp/uv.lock <<EOF
set -e
python - > /tmp/requirements.txt <<'PYTHON'
import tomllib

with open("/tmp/uv.lock", "rb") as file:
    packages = tomllib.load(file)["package"]
for package in packages:
    if package["name"] in ("psycopg", "psycopg-binary"):
        hashes = [f"--hash={wheel['hash']}" for wheel in package["wheels"]]
        print(f"{package['name']}=={package['version']}", *hashes)
PYTHON
pip install --no-cache-dir --root-user-action=ignore --only-binary=:all: --require-hashes -r /tmp/requirements.txt
EOF
ENTRYPOINT ["python", "scripts/seed_catalog.py"]
