# SNRA — Zone Node
## Sistema Nacional de Registros Académicos
### República de Guinea Ecuatorial · Nodo Provincial

[![Version](https://img.shields.io/badge/version-1.0.0-blue)](VERSION)
[![Python](https://img.shields.io/badge/python-3.11+-green)](requirements.txt)
[![Platform](https://img.shields.io/badge/platform-x86__64%20%7C%20ARM64%20%7C%20RPi-orange)](README.md)

---

## Overview

The **Zone Node** is deployed once per province (and on Annobón island).
It runs on the provincial intranet and serves all schools in that province.

- Schools connect via browser — no software installation needed
- Grade staff enter grades via the Excel upload interface
- Student records sync to Ministry Central nightly at 02:00
- Cross-province student transfers use direct peer-to-peer mTLS

One codebase, configured per province via `.env`.

---

## Hardware requirements

### x86_64 (recommended for provinces with large school networks)

| | Minimum | Recommended |
|--|---------|-------------|
| OS | Ubuntu 22.04 LTS | Ubuntu 22.04 LTS |
| CPU | 2 cores x86_64 | 4 cores x86_64 |
| RAM | 4 GB | 8 GB |
| Disk | 100 GB SSD | 500 GB SSD |

### ARM64 / Raspberry Pi (suitable for Annobón or small pilot)

| | Minimum |
|--|---------|
| Device | Raspberry Pi 4 (4 GB RAM minimum, 8 GB recommended) |
| OS | Ubuntu 22.04 LTS 64-bit (arm64) |
| Storage | 64 GB microSD + external USB SSD for uploads |
| Power | UPS recommended — use `snra-watchdog` for auto-recovery |

> The setup script detects your architecture automatically and installs
> the correct dependencies for x86_64 or ARM64.

---

## Quick start

```bash
# 1. Clone
git clone https://github.com/your-org/snra-zone-node.git
cd snra-zone-node

# 2. Install (auto-detects x86_64 or ARM64)
sudo bash scripts/setup.sh

# 3. Configure
cp .env.example .env
nano .env   # Set ZONE_CODE, ZONE_API_KEY, CENTRAL_API_URL

# 4. Create zone admin account
make zone-admin

# 5. Register peer zones (for cross-zone transfers)
make register-peers

# 6. Smoke test
make test

# 7. Check status
make status
```

---

## Zone codes

| Province | Code | Capital |
|----------|------|---------|
| Bioko (Ministry) | BIO | Malabo |
| Litoral | LIT | Bata |
| Centro Sur | CES | Ebolowa |
| Kié-Ntem | KNT | Ebebiyín |
| Wele-Nzas | WNZ | Mongomo |
| Annobón | ANN | Palé |

Set `ZONE_CODE` in `.env` to the appropriate code before first run.

---

## Makefile reference

| Command | Description |
|---------|-------------|
| `make install` | Create virtualenv and install dependencies |
| `make start` | Start zone API + sync timer |
| `make stop` | Stop all services |
| `make restart` | Restart all services |
| `make status` | Show service status + last 20 log lines |
| `make logs` | Tail live application logs |
| `make sync-logs` | Tail sync agent logs |
| `make sync-now` | Run sync to Ministry immediately |
| `make test` | Run smoke tests |
| `make zone-admin` | Create a zone_admin account (interactive) |
| `make register-peers` | Register peer zone nodes |
| `make backup` | Backup SQLite database |
| `make clean` | Remove compiled Python files |

---

## Environment variables

See `.env.example` — every variable is documented inline.
Critical ones:

```env
ZONE_CODE=BIO                    # Your zone code
ZONE_NAME=Bioko                  # Human-readable name
ZONE_API_KEY=<from Ministry>     # Set after Ministry registration
CENTRAL_API_URL=http://192.168.1.10
MTLS_CERT_PATH=certs/zone.crt   # [SECURITY PARTNER] installs these
MTLS_KEY_PATH=certs/zone.key
MTLS_CA_CERT_PATH=certs/ministry_ca.crt
```

---

## School access

Schools open a browser and navigate to:
```
http://<this-server-ip>
```

No software installation. No plugins. Any modern browser works.
Credentials are created by the zone_admin using `make zone-admin`
or via the API.

School staff receive:
- `school_viewer` role — read-only: student search, report cards, transfer requests
- URL and login credentials from the provincial education directorate

Grade entry staff receive:
- `grade_staff` role — can enter/upload grades for assigned schools
- Excel template downloadable from the interface

---

## Cross-zone transfers

When a school searches for a student not in the local registry:

1. System detects the origin zone from the national ID prefix
2. School official clicks "Request transfer"
3. Zone node sends a direct peer-to-peer request to the origin zone (port 5443, mTLS)
4. Origin zone returns the full academic record
5. Both zones log the request — full audit trail

**Internet is only used for cross-zone transfers and nightly Ministry sync.**
All other operations are intranet-only.

---

## Raspberry Pi specific notes

```bash
# After setup, monitor temperature (Pi can throttle if hot)
make pi-temp

# If SD card is failing (common on Pi), move DB to USB SSD:
make pi-move-db

# Enable watchdog for auto-recovery from crashes:
make pi-watchdog
```

The setup script on Pi will:
- Disable swap (protects SD card)
- Enable GPU memory split optimisation
- Set up the USB SSD automount if detected
- Install `rpi-watchdog` for auto-reboot on freeze

---

## Security checklist

- [ ] Secrets set in `.env`
- [ ] ZONE_API_KEY set (from Ministry admin)
- [ ] mTLS certificates installed in `certs/` (`[SECURITY PARTNER]`)
- [ ] mTLS Nginx block uncommented after cert installation
- [ ] Firewall: port 80 from school subnet only
- [ ] Firewall: port 5443 from known zone IPs only (`[NETWORK ENGINEER]`)
- [ ] Daily backup cron: `make backup`
- [ ] Log rotation configured (done by setup.sh)

---

## License

MIT — República de Guinea Ecuatorial, Ministerio de Educación y Ciencia
