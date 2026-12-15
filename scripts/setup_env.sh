#!/usr/bin/env bash
# Create the project's virtual environment in ./.venv and install everything.
# Usage (from the project root):  bash scripts/setup_env.sh
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python3}
if [ ! -d .venv ]; then
  echo "Creating .venv with $($PY --version)"
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python -m ipykernel install --user --name rhizome-takehome --display-name "Python (rhizome-takehome)" || true
echo
echo "Done. Activate with:  source .venv/bin/activate"
