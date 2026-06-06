# certs/

This directory holds the mTLS certificates for cross-zone transfers.

## Required files (NOT included — provided by Ministry security team)

| File | Description |
|------|-------------|
| `zone.crt` | This zone node's certificate (issued by Ministry CA) |
| `zone.key` | This zone node's private key — keep secret |
| `ministry_ca.crt` | Ministry Certificate Authority certificate |

## How to request certificates

Contact the Ministry security partner (`[SECURITY PARTNER]`) with:
- Zone code (e.g. `LIT`)
- Server IP address
- CSR (certificate signing request)

Generate a CSR:
```bash
openssl genrsa -out certs/zone.key 4096
openssl req -new -key certs/zone.key \
    -subj "/CN=LIT/O=SNRA/C=GQ" \
    -out certs/zone.csr
```

Send `zone.csr` to the Ministry security partner.
They return `zone.crt` and `ministry_ca.crt`.

## After installing certificates

1. Verify fingerprint:
   ```bash
   openssl x509 -in certs/zone.crt -fingerprint -sha256 -noout
   ```
2. Share the fingerprint with Ministry admin to update `zone_registry`
3. Uncomment the mTLS server block in `/etc/nginx/sites-available/snra-zone`
4. `sudo nginx -t && sudo systemctl reload nginx`

## Permissions

```bash
chmod 600 certs/zone.key
chmod 644 certs/zone.crt
chmod 644 certs/ministry_ca.crt
```

Private key files (`.key`) are excluded from git via `.gitignore`.
