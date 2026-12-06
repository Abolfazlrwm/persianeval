# PersianEval — reproducible evaluation image.
#
# Build:  docker build -t persianeval .
# Run:    docker run --rm -e OPENAI_API_KEY=sk-... persianeval \
#           run --task reasoning --provider openai --model gpt-4o-mini --rpm 60
# Shell:  docker run --rm -it persianeval bash

FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first for layer caching.
COPY pyproject.toml README.md LICENSE ./
COPY src/ src/
RUN pip install --no-cache-dir .

# Run as an unprivileged user.
RUN useradd --create-home --shell /bin/bash evaluator \
    && chown -R evaluator:evaluator /app
USER evaluator

# Freeze task data integrity checks into the image: fail fast if the
# checksummed v1 datasets do not match SHA256SUMS.
RUN python - <<'PY'
import hashlib, sys
from pathlib import Path

root = Path("src/persianeval/data/v1")
lines = (root / "SHA256SUMS").read_text().splitlines()
for line in lines:
    digest, name = line.split("  ")
    actual = hashlib.sha256((root / name).read_bytes()).hexdigest()
    if actual != digest:
        sys.exit(f"checksum mismatch for {name}")
print(f"verified {len(lines)} checksummed dataset(s)")
PY

ENTRYPOINT ["persianeval"]
CMD ["--help"]

FROM base AS dev

USER root
# Install the dev extra so the image uses exactly the tool versions pinned in
# pyproject.toml (ruff is pinned: its formatter output is version-sensitive).
RUN pip install --no-cache-dir ".[dev]"
COPY tests/ tests/
RUN chown -R evaluator:evaluator /app
USER evaluator
CMD ["bash"]
