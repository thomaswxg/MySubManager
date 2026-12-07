#!/usr/bin/env bash
set -euo pipefail

# MySub Manager Linux one-click installer (systemd + Python venv + Nginx/Caddy)
# Usage: curl -fsSL https://raw.githubusercontent.com/thomaswxg/MySubManager/main/deploy/install.sh | sudo bash -s -- timoo.ccwu.cc

DOMAIN="${1:-timoo.ccwu.cc}"
APP_DIR="/opt/mysub-manager"
SERVICE_USER="${SUDO_USER:-root}"

echo "[1/5] Installing system packages..."
if command -v apt-get >/dev/null 2>&1; then
  apt-get update -y
  apt-get install -y python3 python3-venv python3-pip git curl nginx
elif command -v dnf >/dev/null 2>&1; then
  dnf install -y python3 python3-pip git curl nginx
elif command -v yum >/dev/null 2>&1; then
  yum install -y python3 python3-pip git curl nginx
fi

echo "[2/5] Cloning or updating MySubManager in ${APP_DIR}..."
if [ -d "${APP_DIR}/.git" ]; then
  git -C "${APP_DIR}" pull --ff-only
else
  git clone https://github.com/thomaswxg/MySubManager.git "${APP_DIR}"
fi

echo "[3/5] Setting up Python virtual environment..."
python3 -m venv "${APP_DIR}/backend/.venv"
"${APP_DIR}/backend/.venv/bin/pip" install --upgrade pip
"${APP_DIR}/backend/.venv/bin/pip" install -r "${APP_DIR}/backend/requirements.txt"

mkdir -p "${APP_DIR}/backend/data"

if [ ! -f "${APP_DIR}/backend/.env" ]; then
  echo "[4/5] Generating backend/.env with random encryption & JWT keys..."
  FERNET_KEY=$("${APP_DIR}/backend/.venv/bin/python" -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
  JWT_KEY=$("${APP_DIR}/backend/.venv/bin/python" -c "import secrets; print(secrets.token_urlsafe(48))")
  ADMIN_PASS=$("${APP_DIR}/backend/.venv/bin/python" -c "import secrets; print(secrets.token_urlsafe(16))")
  cat > "${APP_DIR}/backend/.env" <<EOF
APP_NAME=MySub Manager
APP_ENV=production
DEBUG=false
HOST=127.0.0.1
PORT=8000
DATABASE_URL=sqlite:///${APP_DIR}/backend/data/mysub.db
SUBSCRIPTION_ENCRYPTION_KEY=${FERNET_KEY}
JWT_SECRET_KEY=${JWT_KEY}
JWT_EXPIRE_MINUTES=1440
CORS_ORIGINS=https://${DOMAIN},http://${DOMAIN}
ENABLE_SCHEDULER=true
SCHEDULER_POLL_SECONDS=60
DEFAULT_ADMIN_USERNAME=admin
DEFAULT_ADMIN_PASSWORD=${ADMIN_PASS}
EOF
  chmod 600 "${APP_DIR}/backend/.env"
  echo "============================================================"
  echo "Generated initial admin credentials in ${APP_DIR}/backend/.env:"
  echo "  Username: admin"
  echo "  Password: ${ADMIN_PASS}"
  echo "  Encryption Key: ${FERNET_KEY} (BACK THIS UP!)"
  echo "============================================================"
else
  echo "[4/5] Existing ${APP_DIR}/backend/.env found, preserving configuration."
fi

echo "[5/5] Creating systemd service and Nginx reverse proxy for ${DOMAIN}..."
cat > /etc/systemd/system/mysub-manager.service <<EOF
[Unit]
Description=MySub Manager FastAPI Service
After=network.target

[Service]
Type=simple
WorkingDirectory=${APP_DIR}/backend
EnvironmentFile=${APP_DIR}/backend/.env
ExecStart=${APP_DIR}/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now mysub-manager

NGINX_CONF="/etc/nginx/conf.d/mysub-manager.conf"
if [ -d /etc/nginx/sites-available ]; then
  NGINX_CONF="/etc/nginx/sites-available/mysub-manager"
fi

cat > "${NGINX_CONF}" <<EOF
server {
    listen 80;
    server_name ${DOMAIN};

    client_max_body_size 16M;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
EOF

if [ -d /etc/nginx/sites-enabled ]; then
  ln -sf "${NGINX_CONF}" /etc/nginx/sites-enabled/mysub-manager
fi

nginx -t && systemctl reload nginx
echo "Deployment complete! Check service: systemctl status mysub-manager"
