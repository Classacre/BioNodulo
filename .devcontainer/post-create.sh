#!/usr/bin/env bash
set -euo pipefail

echo "=== BioNodulo devcontainer setup ==="

# Install R
echo "Installing R..."
sudo apt-get update
sudo apt-get install -y --no-install-recommends r-base r-base-dev

# Install project Python deps into .venv, the interpreter devcontainer.json
# points the editor at.
echo "Installing Python dependencies..."
python -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[dev]"

# Install frontend deps
echo "Installing frontend dependencies..."
cd web && npm ci

echo "=== Setup complete ==="
echo "From the repository root, run 'make dev' to start the API and frontend."
