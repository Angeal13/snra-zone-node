VENV        = venv
PYTHON      = $(VENV)/bin/python
PIP         = $(VENV)/bin/pip
INSTALL_DIR = /opt/snra/zone
SERVICE     = snra-zone
SYNC_SVC    = snra-sync
LOG_FILE    = /opt/snra/zone/logs/zone.log
SYNC_LOG    = /opt/snra/zone/logs/sync.log
BACKUP_DIR  = /opt/snra/zone/backups

.PHONY: install start stop restart status logs sync-logs sync-now test \
        zone-admin register-peers backup clean help \
        pi-temp pi-move-db pi-watchdog

help:
	@echo ""
	@echo "SNRA Zone Node — Available commands"
	@echo "------------------------------------"
	@echo "  make install        Install Python dependencies"
	@echo "  make start          Start zone API and sync timer"
	@echo "  make stop           Stop all services"
	@echo "  make restart        Restart all services"
	@echo "  make status         Show service status"
	@echo "  make logs           Tail application logs"
	@echo "  make sync-logs      Tail sync agent logs"
	@echo "  make sync-now       Run sync to Ministry immediately"
	@echo "  make test           Run smoke tests"
	@echo "  make zone-admin     Create a zone_admin account"
	@echo "  make register-peers Register peer zone nodes"
	@echo "  make backup         Backup SQLite database"
	@echo "  make clean          Remove compiled Python files"
	@echo ""
	@echo "  Raspberry Pi only:"
	@echo "  make pi-temp        Show CPU temperature"
	@echo "  make pi-move-db     Move database to USB SSD"
	@echo "  make pi-watchdog    Enable auto-recovery watchdog"
	@echo ""

install:
	@echo "[SNRA] Installing dependencies..."
	python3.11 -m venv $(VENV)
	$(PIP) install --upgrade pip --quiet
	$(PIP) install -r requirements.txt --quiet
	@echo "[SNRA] Done."

start:
	systemctl start $(SERVICE) $(SYNC_SVC).timer
	@sleep 1
	@systemctl is-active $(SERVICE) && echo "[SNRA] Zone API started." || echo "[SNRA] ERROR starting service."

stop:
	systemctl stop $(SERVICE) $(SYNC_SVC).timer
	@echo "[SNRA] Services stopped."

restart:
	systemctl restart $(SERVICE)
	@sleep 1
	@systemctl is-active $(SERVICE) && echo "[SNRA] Restarted." || echo "[SNRA] ERROR."

status:
	@echo "=== Zone API ==="
	@systemctl status $(SERVICE) --no-pager -l | head -15
	@echo ""
	@echo "=== Sync Timer ==="
	@systemctl status $(SYNC_SVC).timer --no-pager | head -8
	@echo ""
	@echo "=== Last 20 log lines ==="
	@tail -20 $(LOG_FILE) 2>/dev/null || echo "(no log yet)"

logs:
	tail -f $(LOG_FILE)

sync-logs:
	tail -f $(SYNC_LOG)

sync-now:
	@echo "[SNRA] Running manual sync to Ministry Central..."
	@test -f .env || (echo "ERROR: .env not found." && exit 1)
	$(PYTHON) sync/sync_agent.py

test:
	@echo "[SNRA] Running smoke tests..."
	$(PYTHON) -m pytest tests/ -v --tb=short

zone-admin:
	@test -f .env || (echo "ERROR: .env not found. Copy .env.example first." && exit 1)
	$(PYTHON) scripts/create_zone_admin.py

register-peers:
	@test -f .env || (echo "ERROR: .env not found." && exit 1)
	$(PYTHON) scripts/register_peers.py

backup:
	@echo "[SNRA] Backing up database..."
	@mkdir -p $(BACKUP_DIR)
	@. .env && cp $${DATABASE_URL#sqlite:///} \
		$(BACKUP_DIR)/zone_backup_$$(date +%Y%m%d_%H%M%S).db
	@echo "[SNRA] Backup saved."
	@ls -lh $(BACKUP_DIR)/*.db | tail -3

clean:
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

# ── Raspberry Pi specific ──────────────────────────────────────
pi-temp:
	@echo "CPU temperature:"
	@cat /sys/class/thermal/thermal_zone0/temp | awk '{printf "%.1f°C\n", $$1/1000}'
	@vcgencmd measure_temp 2>/dev/null || true

pi-move-db:
	@echo "[SNRA] Moving database to USB SSD..."
	@USB_PATH=$$(lsblk -o NAME,TRAN,MOUNTPOINT | grep usb | awk '{print $$3}' | head -1); \
	if [ -z "$$USB_PATH" ]; then \
	    echo "ERROR: No mounted USB drive found. Mount it first."; exit 1; \
	fi; \
	mkdir -p $$USB_PATH/snra; \
	. .env; \
	DB_PATH=$${DATABASE_URL#sqlite:///}; \
	cp $$DB_PATH $$USB_PATH/snra/zone.db; \
	sed -i "s|DATABASE_URL=.*|DATABASE_URL=sqlite:////$$USB_PATH/snra/zone.db|" .env; \
	echo "[SNRA] Database moved to $$USB_PATH/snra/zone.db"; \
	echo "[SNRA] Restarting service..."; \
	systemctl restart $(SERVICE)

pi-watchdog:
	@systemctl enable snra-watchdog.timer --quiet
	@systemctl start snra-watchdog.timer
	@echo "[SNRA] Watchdog enabled (checks every 5 minutes)."
