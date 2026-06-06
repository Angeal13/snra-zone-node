#!/usr/bin/env python3
# zone_node/scripts/register_peers.py
"""
Register all known peer zones in the local zone registry.
Run after setup_zone.sh on each zone node.
Update the PEERS list with the actual IP of each deployed zone node.

[NETWORK ENGINEER]: replace placeholder IPs with actual static IPs of each server.
[SECURITY PARTNER]: add cert_fingerprint for each peer after issuing certs.
  Get fingerprint: openssl x509 -in peer.crt -fingerprint -sha256 -noout
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from app.models import db, ZoneRegistry

# ── UPDATE THESE IPs BEFORE RUNNING ──────────────────────────
PEERS = [
    # zone_code, zone_name,         ip_or_hostname,       cert_fingerprint (fill after cert issuance)
    ('BIO', 'Bioko',       '192.168.1.10',   None),  # Ministry server
    ('LIT', 'Litoral',     '10.0.2.10',      None),  # [NETWORK ENGINEER]: set actual IP
    ('CES', 'Centro Sur',  '10.0.3.10',      None),
    ('KNT', 'Kié-Ntem',    '10.0.4.10',      None),
    ('WNZ', 'Wele-Nzas',   '10.0.5.10',      None),
    ('ANN', 'Annobón',     '10.0.6.10',      None),
]

THIS_ZONE = os.environ.get('ZONE_CODE', 'BIO')

app = create_app()
with app.app_context():
    registered = 0
    for code, name, ip, fingerprint in PEERS:
        if code == THIS_ZONE:
            continue  # don't register self
        existing = ZoneRegistry.query.filter_by(zone_code=code).first()
        if existing:
            existing.api_endpoint    = ip
            existing.cert_fingerprint = fingerprint
            print(f"  Updated: {code} ({name}) → {ip}")
        else:
            peer = ZoneRegistry(
                zone_code        = code,
                zone_name        = name,
                api_endpoint     = ip,
                cert_fingerprint = fingerprint,
                is_active        = True,
            )
            db.session.add(peer)
            print(f"  Registered: {code} ({name}) → {ip}")
        registered += 1

    db.session.commit()
    print(f"\n{registered} peer zones registered.")
    print("Remember to add cert_fingerprint values once certificates are issued.")
