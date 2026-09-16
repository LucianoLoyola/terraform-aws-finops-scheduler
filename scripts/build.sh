#!/usr/bin/env bash
#
# Build the AWS-FinOps-Scheduler Lambda deployment package (Task 17.1).
#
# Pipeline:
#   1. Build the React SPA (Vite) -> emits into backend/static/ (index.html +
#      hashed assets/), which the Lambda serves with SPA-route fallback
#      (Req 10.3, 10.4).
#   2. Assemble the Python backend + the built SPA into a single zip that the
#      Terraform module consumes as the Lambda artifact (var.lambda_zip_path).
#
# Output: .build/lambda.zip
#
# Requirements: Node >= 20 (Vite 8), Python >= 3.11. The script is idempotent
# and safe to re-run.
set -euo pipefail

# --- resolve paths ----------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
FRONTEND_DIR="${ROOT_DIR}/frontend"
BACKEND_DIR="${ROOT_DIR}/backend"
STATIC_DIR="${BACKEND_DIR}/static"
BUILD_DIR="${ROOT_DIR}/.build"
STAGE_DIR="${BUILD_DIR}/package"
ZIP_PATH="${BUILD_DIR}/lambda.zip"

echo "==> AWS-FinOps-Scheduler build"
echo "    root:     ${ROOT_DIR}"
echo "    output:   ${ZIP_PATH}"

# --- 1. build the frontend SPA into backend/static --------------------------
echo "==> [1/3] Building frontend SPA (Vite -> backend/static)"
if command -v npm >/dev/null 2>&1; then
  (
    cd "${FRONTEND_DIR}"
    if [ ! -d node_modules ]; then
      echo "    installing frontend dependencies..."
      npm ci --legacy-peer-deps 2>/dev/null || npm install --legacy-peer-deps
    fi
    npm run build
  )
else
  echo "ERROR: npm not found. Install Node >= 20 (e.g. via nvm) and retry." >&2
  exit 1
fi

if [ ! -f "${STATIC_DIR}/index.html" ]; then
  echo "ERROR: frontend build did not produce ${STATIC_DIR}/index.html" >&2
  exit 1
fi

# --- 2. stage the backend + static bundle -----------------------------------
echo "==> [2/3] Staging backend + SPA into deployment package"
rm -rf "${STAGE_DIR}"
mkdir -p "${STAGE_DIR}"

# Copy the Python source (handler, router, domain, services, repositories,
# auth, and the built static bundle). Exclude tests, caches, and the venv.
rsync -a \
  --exclude "tests/" \
  --exclude "__pycache__/" \
  --exclude "*.pyc" \
  --exclude ".venv/" \
  --exclude ".pytest_cache/" \
  --exclude ".hypothesis/" \
  --exclude "requirements-dev.txt" \
  "${BACKEND_DIR}/" "${STAGE_DIR}/"

# Vendor the runtime Python dependencies into the package.
if [ -f "${BACKEND_DIR}/requirements.txt" ]; then
  echo "    installing runtime dependencies into the package..."
  python3 -m pip install \
    --quiet \
    --disable-pip-version-check \
    --target "${STAGE_DIR}" \
    -r "${BACKEND_DIR}/requirements.txt"
fi

# --- 3. zip the package -----------------------------------------------------
echo "==> [3/3] Creating ${ZIP_PATH}"
rm -f "${ZIP_PATH}"
(
  cd "${STAGE_DIR}"
  # -X strips extra file attributes for a more reproducible archive.
  zip -q -r -X "${ZIP_PATH}" . -x "*.pyc" -x "*/__pycache__/*"
)

echo "==> Done: ${ZIP_PATH}"
echo "    Point the Terraform module's lambda_zip_path at this artifact."
