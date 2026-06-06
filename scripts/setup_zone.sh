#!/bin/bash
# =============================================================================
# SNRA Zone Node — Setup Script
# Run on the province server (Ubuntu 22.04, min 8GB RAM)
# Run as: sudo bash setup_zone.sh
#
# Before running:
#   1. Set ZONE_CODE and ZONE_NAME variables below
#   2. Have the Ministry CA certificate ready (ministry_ca.crt)
#   3. Have your zone certificate and key from the Ministry CA (zone.crt / zone.key)
#      [SECURITY PARTNER]: issue these before deployment
# =============================================================================
set -e

# ── CONFIGURE THESE BEFORE RUNNING ───────────────────────────
ZONE_CODE="BIO"        # BIO | LIT | CES | KNT | WNZ | ANN
ZONE_NAME="Bioko"
MINISTRY_IP="192.168.1.10"
# ─────────────────────────────────────────────────────────────

echo "============================================="
echo "  SNRA Zone Node — $ZONE_NAME ($ZONE_CODE)"
echo "  Sistema Nacional de Registros Académicos"
echo "============================================="

# ── System packages ───────────────────────────────────────────
echo "[1/7] Installing system packages..."
apt-get update -qq
apt-get install -y python3 python3-pip python3-venv nginx ufw curl sqlite3 \
    libssl-dev

# ── App directories ───────────────────────────────────────────
echo "[2/7] Setting up directories..."
mkdir -p /opt/snra/zone/{data,uploads/photos,logs,certs}
cp -r . /opt/snra/zone/app
cd /opt/snra/zone/app

python3 -m venv venv
source venv/bin/activate
pip install --quiet -r requirements.txt
echo "  Python environment ready"

# ── Environment ───────────────────────────────────────────────
echo "[3/7] Configuring environment..."
if [ ! -f .env ]; then
    cp .env.example .env
    SECRET=$(python3 -c "import secrets; print(secrets.token_hex(32))")
    JWT=$(python3 -c "import secrets; print(secrets.token_hex(32))")
    sed -i "s/REPLACE_WITH_STRONG_RANDOM_STRING/$SECRET/"          .env
    sed -i "s/REPLACE_WITH_DIFFERENT_STRONG_RANDOM_STRING/$JWT/"   .env
    sed -i "s/ZONE_CODE=BIO/ZONE_CODE=$ZONE_CODE/"                 .env
    sed -i "s/ZONE_NAME=Bioko/ZONE_NAME=$ZONE_NAME/"               .env
    sed -i "s|CENTRAL_API_URL=.*|CENTRAL_API_URL=http://$MINISTRY_IP|" .env
    echo "  .env created"
    echo ""
    echo "  *** ACTION REQUIRED ***"
    echo "  1. Set ZONE_API_KEY in .env (from Ministry admin)"
    echo "  2. Copy certificates to /opt/snra/zone/certs/"
    echo "     - ministry_ca.crt  (from Ministry [SECURITY PARTNER])"
    echo "     - zone.crt         (this zone's cert, issued by Ministry CA)"
    echo "     - zone.key         (this zone's private key)"
    echo ""
fi

# ── Certificate directory permissions ─────────────────────────
echo "[4/7] Setting up certificate directory..."
chmod 700 /opt/snra/zone/certs
chmod 600 /opt/snra/zone/certs/*.key 2>/dev/null || true
echo "  Certs dir secured (add zone.crt, zone.key, ministry_ca.crt)"

# ── Systemd: zone API ─────────────────────────────────────────
echo "[5/7] Creating systemd services..."
cat > /etc/systemd/system/snra-zone.service <<EOF
[Unit]
Description=SNRA Zone Node API ($ZONE_NAME)
After=network.target

[Service]
Type=simple
User=www-data
WorkingDirectory=/opt/snra/zone/app
EnvironmentFile=/opt/snra/zone/app/.env
ExecStart=/opt/snra/zone/app/venv/bin/python run.py
Restart=always
RestartSec=5
StandardOutput=append:/opt/snra/zone/logs/zone.log
StandardError=append:/opt/snra/zone/logs/zone.log

[Install]
WantedBy=multi-user.target
EOF

# Systemd: sync timer (nightly 02:00)
cat > /etc/systemd/system/snra-sync.service <<EOF
[Unit]
Description=SNRA Nightly Sync to Ministry ($ZONE_NAME)
After=network.target snra-zone.service

[Service]
Type=oneshot
User=www-data
WorkingDirectory=/opt/snra/zone/app
EnvironmentFile=/opt/snra/zone/app/.env
ExecStart=/opt/snra/zone/app/venv/bin/python sync/sync_agent.py
StandardOutput=append:/opt/snra/zone/logs/sync.log
StandardError=append:/opt/snra/zone/logs/sync.log
EOF

cat > /etc/systemd/system/snra-sync.timer <<EOF
[Unit]
Description=SNRA Nightly Sync Timer

[Timer]
OnCalendar=*-*-* 02:00:00
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable snra-zone snra-sync.timer
systemctl start  snra-zone snra-sync.timer
echo "  Zone API started · Sync timer: nightly 02:00"

# ── Nginx: two listeners ───────────────────────────────────────
echo "[6/7] Configuring Nginx..."
# Port 80: school intranet access (HTTP)
# Port 5443: inter-zone mTLS transfers (configured by [SECURITY PARTNER])
cat > /etc/nginx/sites-available/snra-zone <<EOF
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

# [SECURITY PARTNER]: uncomment and configure mTLS block below
# server {
#     listen 5443 ssl;
#     ssl_certificate         /opt/snra/zone/certs/zone.crt;
#     ssl_certificate_key     /opt/snra/zone/certs/zone.key;
#     ssl_client_certificate  /opt/snra/zone/certs/ministry_ca.crt;
#     ssl_verify_client       on;
#     ssl_protocols           TLSv1.3;
#     location /api/transfer/ {
#         proxy_pass http://127.0.0.1:5001;
#         proxy_set_header X-Client-Cert-Fingerprint \$ssl_client_fingerprint;
#     }
# }
EOF

ln -sf /etc/nginx/sites-available/snra-zone /etc/nginx/sites-enabled/
rm -f  /etc/nginx/sites-enabled/default
nginx -t && systemctl restart nginx

# ── Firewall ──────────────────────────────────────────────────
echo "[7/7] Configuring firewall..."
ufw allow from 192.168.1.0/24 to any port 80   comment "School intranet"
ufw allow from 192.168.0.0/8  to any port 5443 comment "Inter-zone mTLS transfers"
# [NETWORK ENGINEER]: restrict port 5443 to known zone node IPs only, not entire /8
ufw allow OpenSSH
ufw --force enable

chown -R www-data:www-data /opt/snra/zone/uploads /opt/snra/zone/logs /opt/snra/zone/data
chmod 750 /opt/snra/zone/certs

echo ""
echo "============================================="
echo "  Zone Node ($ZONE_NAME / $ZONE_CODE) ready"
echo ""
echo "  School access:  http://<this-server-ip>"
echo "  Zone transfers: https://<this-server-ip>:5443  (after mTLS setup)"
echo "  Health check:   http://<this-server-ip>/health"
echo ""
echo "  NEXT STEPS:"
echo "  1. Add to /opt/snra/zone/app/.env:"
echo "     ZONE_API_KEY=<key from Ministry>"
echo "  2. Copy certs to /opt/snra/zone/certs/"
echo "     [SECURITY PARTNER installs these]"
echo "  3. Uncomment mTLS block in Nginx config"
echo "  4. systemctl restart snra-zone nginx"
echo "  5. python scripts/create_zone_admin.py"
echo "  6. Register peer zones:"
echo "     python scripts/register_peers.py"
echo "============================================="
