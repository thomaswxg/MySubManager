#!/usr/bin/env bash
set -euo pipefail

# MySub Manager Non-Root PaaS Installer (installs into ~/mysub-manager without sudo)
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/thomaswxg/MySubManager/main/deploy/install-paas.sh | bash -s -- 8000 timoo.ccwu.cc

PORT="${1:-8000}"
DOMAIN="${2:-timoo.ccwu.cc}"
APP_DIR="${HOME}/mysub-manager"
BACKEND_DIR="${APP_DIR}/backend"

echo "[1/5] Checking Python and Git..."
command -v python3 >/dev/null 2>&1 || { echo "ERROR: python3 is required"; exit 1; }
command -v git >/dev/null 2>&1 || { echo "ERROR: git is required"; exit 1; }
python3 --version

echo "[2/5] Cloning or updating MySubManager into ${APP_DIR}..."
if [ -d "${APP_DIR}/.git" ]; then
  git -C "${APP_DIR}" pull --ff-only
else
  git clone https://github.com/thomaswxg/MySubManager.git "${APP_DIR}"
fi

echo "[3/5] Installing Python dependencies in user space..."
PY_BIN="python3"
if python3 -m venv "${BACKEND_DIR}/.venv" 2>/dev/null; then
  PY_BIN="${BACKEND_DIR}/.venv/bin/python"
  "${PY_BIN}" -m pip install --upgrade pip >/dev/null
  "${PY_BIN}" -m pip install -r "${BACKEND_DIR}/requirements.txt"
else
  echo "python3-venv unavailable, falling back to pip --user..."
  rm -rf "${BACKEND_DIR}/.venv"
  python3 -m pip install --user -r "${BACKEND_DIR}/requirements.txt" || \
    python3 -m pip install --user --break-system-packages -r "${BACKEND_DIR}/requirements.txt"
fi

mkdir -p "${BACKEND_DIR}/data"

if [ ! -f "${BACKEND_DIR}/.env" ]; then
  echo "[4/5] Creating ${BACKEND_DIR}/.env..."
  FERNET_KEY=$("${PY_BIN}" -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
  JWT_KEY=$("${PY_BIN}" -c "import secrets; print(secrets.token_urlsafe(48))")
  ADMIN_PASS=$("${PY_BIN}" -c "import secrets; print(secrets.token_urlsafe(14))")
  cat > "${BACKEND_DIR}/.env" <<EOF
APP_NAME=MySub Manager
APP_ENV=production
DEBUG=false
HOST=0.0.0.0
PORT=${PORT}
DATABASE_URL=sqlite:///${BACKEND_DIR}/data/mysub.db
SUBSCRIPTION_ENCRYPTION_KEY=${FERNET_KEY}
JWT_SECRET_KEY=${JWT_KEY}
JWT_EXPIRE_MINUTES=1440
CORS_ORIGINS=https://${DOMAIN},http://${DOMAIN},http://127.0.0.1:${PORT}
ENABLE_SCHEDULER=true
SCHEDULER_POLL_SECONDS=60
DEFAULT_ADMIN_USERNAME=admin
DEFAULT_ADMIN_PASSWORD=${ADMIN_PASS}
EOF
  chmod 600 "${BACKEND_DIR}/.env"
  echo "============================================================"
  echo "Initial admin credentials saved in ${BACKEND_DIR}/.env:"
  echo "  Username: admin"
  echo "  Password: ${ADMIN_PASS}"
  echo "  Encryption Key: ${FERNET_KEY} (Please back this up!)"
  echo "============================================================"
else
  echo "[4/5] Existing ${BACKEND_DIR}/.env found, keeping it."
fi

echo "[5/5] Creating start.sh / stop.sh / status.sh and starting server..."
cat > "${APP_DIR}/start.sh" <<EOF
#!/usr/bin/env bash
set -e
cd "${BACKEND_DIR}"
if [ -f mysub.pid ] && kill -0 \$(cat mysub.pid) 2>/dev/null; then
  echo "MySub Manager is already running (PID \$(cat mysub.pid))"
  exit 0
fi
nohup "${PY_BIN}" "${BACKEND_DIR}/run.py" > "${BACKEND_DIR}/data/server.log" 2>&1 &
echo \$! > "${BACKEND_DIR}/mysub.pid"
sleep 2
echo "Started MySub Manager (PID \$(cat "${BACKEND_DIR}/mysub.pid")) on port ${PORT}"
EOF

cat > "${APP_DIR}/stop.sh" <<EOF
#!/usr/bin/env bash
cd "${BACKEND_DIR}"
if [ -f mysub.pid ]; then
  PID=\$(cat mysub.pid)
  kill "\$PID" 2>/dev/null || true
  rm -f mysub.pid
  echo "Stopped PID \$PID"
else
  echo "Not running"
fi
EOF

cat > "${APP_DIR}/status.sh" <<EOF
#!/usr/bin/env bash
cd "${BACKEND_DIR}"
if [ -f mysub.pid ] && kill -0 \$(cat mysub.pid) 2>/dev/null; then
  echo "Running (PID \$(cat mysub.pid))"
  curl -s "http://127.0.0.1:${PORT}/health" || true
  echo
else
  echo "Stopped"
fi
EOF

chmod +x "${APP_DIR}/start.sh" "${APP_DIR}/stop.sh" "${APP_DIR}/status.sh"

"${APP_DIR}/stop.sh" >/dev/null 2>&1 || true
"${APP_DIR}/start.sh"
sleep 2
"${APP_DIR}/status.sh"
echo "Log file: ${BACKEND_DIR}/data/server.log"
