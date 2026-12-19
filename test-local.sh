#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
uv run --locked ruff check src tests
uv run --locked ruff format --check src tests
uv run --locked mypy src
exec uv run --locked pytest "$@"
