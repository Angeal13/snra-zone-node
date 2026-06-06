#!/bin/bash
# =============================================================================
# SNRA Zone Node — Setup Script
# Supports: x86_64 (Ubuntu 22.04) and ARM64 (Raspberry Pi 4, Ubuntu 22.04)
#
# Usage: sudo bash scripts/setup.sh
# =============================================================================
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(dirname "$SCRIPT_DIR")"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; NC='\033[0m'
info()  { echo -e "${BLUE}[SNRA]${NC} $1"; }
ok()    { echo -e "${GREEN}[OK]${NC} $1"; }
warn()  { echo -e "${YELLOW}[WARN]${NC} $1"; }
error() { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }

echo ""
echo "============================================="
echo "  SNRA Zone Node — Setup"
echo "  Sistema Nacional de Registros Académicos"
echo "============================================="

# ── Architecture detection ────────────────────────────────────
ARCH=$(uname -m)
IS_PI=false
IS_ARM=false

info "Detected architecture: $ARCH"

if [[ "$ARCH" == "aarch64" ]]; then
    IS_ARM=true
    # Check if running on actual Raspberry Pi
    if grep -q "Raspberry Pi" /proc/cpuinfo 2>/dev/null || \
       grep -q "raspberrypi" /etc/hostname 2>/dev/null; then
        IS_PI=true
        info "Raspberry Pi detected — enabling Pi-specific optimisations"
    else
        info "ARM64 server detected"
    fi
elif [[ "$ARCH" == "x86_64" ]]; then
    info "x86_64 server detected"
else
    warn "Untested architecture: $ARCH"
fi

[[ $EUID -ne 0 ]] && error "Run as root: sudo bash scripts/setup.sh"

# Read zone config before starting
echo ""
read -p "  Zone code (BIO/LIT/CES/KNT/WNZ/ANN): " ZONE_CODE
read -p "  Zone name (e.g. Bioko): " ZONE_NAME
read -p "  Ministry server IP (default 192.168.1.10): " MINISTRY_IP
MINISTRY_IP=${MINISTRY_IP:-192.168.1.10}
echo ""

# ── Step 1: System packages ───────────────────────────────────
info "[1/7] Installing system packages..."
apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y \
    python3.11 python3.11-venv python3-pip \
    nginx ufw curl git sqlite3 \
    libssl-dev build-essential pkg-config

if $IS_PI; then
    apt-get install -y libraspberrypi-bin watchdog --no-install-recommends 2>/dev/null || true
fi
ok "System packages installed"

# ── Step 2: Pi optimisations ──────────────────────────────────
if $IS_PI; then
    info "[Pi] Applying Raspberry Pi optimisations..."

    # Disable swap to protect SD card
    systemctl disable dphys-swapfile 2>/dev/null || true
    swapoff -a 2>/dev/null || true

    # Reduce GPU memory (no display needed)
    if ! grep -q "gpu_mem=16" /boot/config.txt 2>/dev/null; then
        echo "gpu_mem=16" >> /boot/config.txt
    fi

    # Check for USB SSD
    USB_SSD=$(lsblk -o NAME,TRAN,TYPE | grep -E "usb.*disk" | awk '{print $1}' | head -1)
    if [ -n "$USB_SSD" ]; then
        warn "[Pi] USB drive detected: /dev/$USB_SSD"
        warn "[Pi] For reliability, store the database on the USB SSD."
        warn "[Pi] Set DATABASE_URL in .env to: sqlite:////media/usb/snra/zone.db"
        warn "[Pi] Run 'make pi-move-db' after setup to migrate."
    fi

    ok "[Pi] Optimisations applied"
fi

# ── Step 3: App directory ─────────────────────────────────────
info "[2/7] Setting up application directory..."
INSTALL_DIR=/opt/snra/zone
mkdir -p $INSTALL_DIR/data
mkdir -p $INSTALL_DIR/uploads/photos
mkdir -p $INSTALL_DIR/logs
mkdir -p $INSTALL_DIR/certs
mkdir -p $INSTALL_DIR/backups

rsync -a --exclude='.git' --exclude='venv' --exclude='*.pyc' \
      "$APP_DIR/" "$INSTALL_DIR/"
cd $INSTALL_DIR

python3.11 -m venv venv
venv/bin/pip install --upgrade pip --quiet
venv/bin/pip install -r requirements.txt --quiet
ok "Python environment ready"

# ── Step 4: .env ──────────────────────────────────────────────
info "[3/7] Configuring environment..."
if [ ! -f $INSTALL_DIR/.env ]; then
    cp $INSTALL_DIR/.env.example $INSTALL_DIR/.env
    SECRET=$(python3.11 -c "import secrets; print(secrets.token_hex(32))")
    JWT=$(python3.11 -c "import secrets; print(secrets.token_hex(32))")
    sed -i "s|SECRET_KEY=.*|SECRET_KEY=$SECRET|"             $INSTALL_DIR/.env
    sed -i "s|JWT_SECRET_KEY=.*|JWT_SECRET_KEY=$JWT|"         $INSTALL_DIR/.env
    sed -i "s|ZONE_CODE=.*|ZONE_CODE=$ZONE_CODE|"             $INSTALL_DIR/.env
    sed -i "s|ZONE_NAME=.*|ZONE_NAME=$ZONE_NAME|"             $INSTALL_DIR/.env
    sed -i "s|CENTRAL_API_URL=.*|CENTRAL_API_URL=http://$MINISTRY_IP|" $INSTALL_DIR/.env
    ok ".env created"
    warn "ACTION REQUIRED: Edit /opt/snra/zone/.env"
    warn "  → Set ZONE_API_KEY (from Ministry admin after registering this zone)"
else
    warn ".env already exists — skipping"
fi

# Set cert paths for Pi (different storage path)
if $IS_PI && [ -n "$USB_SSD" ]; then
    sed -i "s|DATABASE_URL=.*|DATABASE_URL=sqlite:////media/usb/snra/zone.db|" \
        $INSTALL_DIR/.env
fi

# ── Step 5: Systemd services ──────────────────────────────────
info "[4/7] Installing systemd services..."

# Zone API service
cp $INSTALL_DIR/systemd/snra-zone.service /etc/systemd/system/
cp $INSTALL_DIR/systemd/snra-sync.service /etc/systemd/system/
cp $INSTALL_DIR/systemd/snra-sync.timer   /etc/systemd/system/

# Pi watchdog
if $IS_PI; then
    cat > /etc/systemd/system/snra-watchdog.service <<EOF
[Unit]
Description=SNRA Zone Watchdog
After=snra-zone.service

[Service]
Type=oneshot
ExecStart=/bin/bash -c 'curl -sf http://localhost/health || systemctl restart snra-zone'

[Install]
WantedBy=multi-user.target
EOF
    cat > /etc/systemd/system/snra-watchdog.timer <<EOF
[Unit]
Description=SNRA Zone Watchdog Timer

[Timer]
OnBootSec=5min
OnUnitActiveSec=5min

[Install]
WantedBy=timers.target
EOF
    systemctl daemon-reload
    systemctl enable snra-watchdog.timer --quiet
    ok "[Pi] Watchdog installed (checks every 5 minutes)"
fi

systemctl daemon-reload
systemctl enable snra-zone snra-sync.timer --quiet
systemctl start  snra-zone snra-sync.timer
ok "Services started · Sync timer: nightly 02:00"

# ── Step 6: Nginx ─────────────────────────────────────────────
info "[5/7] Configuring Nginx..."
cat > /etc/nginx/sites-available/snra-zone <<NGINX
server {
    listen 80;
    server_name _;
    client_max_body_size 15M;

    location / {
        proxy_pass         http://127.0.0.1:5001;
        proxy_set_header   Host \$host;
        proxy_set_header   X-Real-IP \$remote_addr;
        proxy_read_timeout 60;
    }
}

# [SECURITY PARTNER]: uncomment after mTLS certificates are installed
# server {
#     listen 5443 ssl;
#     ssl_certificate         /opt/snra/zone/certs/zone.crt;
#     ssl_certificate_key     /opt/snra/zone/certs/zone.key;
#     ssl_client_certificate  /opt/snra/zone/certs/ministry_ca.crt;
#     ssl_verify_client       on;
#     ssl_protocols           TLSv1.3;
#     ssl_ciphers             TLS_AES_256_GCM_SHA384:TLS_CHACHA20_POLY1305_SHA256;
#     location /api/transfer/ {
#         proxy_pass http://127.0.0.1:5001;
#         proxy_set_header X-Client-Cert-Fingerprint \$ssl_client_fingerprint;
#     }
# }
NGINX

ln -sf /etc/nginx/sites-available/snra-zone /etc/nginx/sites-enabled/
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl restart nginx
ok "Nginx configured"

# ── Step 7: Firewall ──────────────────────────────────────────
info "[6/7] Configuring firewall..."
ufw allow from 192.168.0.0/16 to any port 80   comment "School intranet"
ufw allow from 0.0.0.0/0      to any port 5443 comment "Inter-zone mTLS (restrict after certs)"
ufw allow OpenSSH
ufw --force enable
ok "Firewall configured"

# ── Permissions ───────────────────────────────────────────────
info "[7/7] Setting permissions..."
chown -R www-data:www-data /opt/snra/zone/uploads /opt/snra/zone/logs \
    /opt/snra/zone/data /opt/snra/zone/backups
chmod 700 /opt/snra/zone/certs

# Logrotate
cat > /etc/logrotate.d/snra-zone <<LOGROTATE
/opt/snra/zone/logs/*.log {
    daily
    missingok
    rotate 14
    compress
    delaycompress
    notifempty
}
LOGROTATE
ok "Permissions and log rotation configured"

echo ""
echo "============================================="
echo "  Zone Node ($ZONE_NAME / $ZONE_CODE) ready!"
echo ""
echo "  School access: http://<this-server-ip>"
echo "  Health check:  curl http://localhost/health"
echo ""
echo "  NEXT STEPS:"
echo "  1. Edit /opt/snra/zone/.env"
echo "     → Set ZONE_API_KEY (from Ministry admin)"
echo "  2. cd /opt/snra/zone && make zone-admin"
echo "  3. make register-peers"
echo "  4. make test"
if $IS_PI; then
echo ""
echo "  Raspberry Pi notes:"
echo "  → Run 'make pi-temp' to monitor temperature"
echo "  → Run 'make pi-move-db' if USB SSD is attached"
fi
echo "  5. [SECURITY PARTNER] Install mTLS certs in certs/"
echo "     Then uncomment the mTLS Nginx block."
echo "============================================="
