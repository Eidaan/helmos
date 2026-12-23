#!/usr/bin/env bash
# Pin every Python package again, with hashes: requirements.lock (the server), requirements-dev.lock
# (tests) and ../requirements.txt (Vercel). Needs uv. Add --upgrade to move to newer versions.
set -euo pipefail
cd "$(dirname "$0")"
opts=(--universal --python-version 3.12 -q)
uv pip compile pyproject.toml "${opts[@]}" --generate-hashes -o requirements.lock "$@"
uv pip compile pyproject.toml "${opts[@]}" --extra dev --generate-hashes -c requirements.lock -o requirements-dev.lock
head -2 ../requirements.txt > ../requirements.new
uv pip compile pyproject.toml "${opts[@]}" --no-annotate --no-header --no-emit-package uvicorn -c requirements.lock >> ../requirements.new
mv ../requirements.new ../requirements.txt
