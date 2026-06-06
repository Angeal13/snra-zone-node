# Changelog

## [1.0.0] — 2025-06

### Initial release

- SQLite local database — fully offline capable
- Spanish grading: 0–10 numeric, Insuficiente/Suficiente/Bien/Notable/Sobresaliente
- Three trimesters + June/September recovery periods
- Grade entry via single API or bulk Excel upload
- Excel template pre-filled with student roster and course list
- Spanish boletín de notas PDF per student per academic year
- Student search: local registry (instant) + cross-zone peer-to-peer request
- mTLS hooks for cross-zone transfers (activate after cert installation)
- Full audit log on every request (inbound and outbound)
- Nightly sync to Ministry Central (push model)
- Role system: zone_admin / grade_staff / school_viewer
- School registration with auto-generated zone-scoped codes
- Architecture-aware setup: x86_64 and ARM64 / Raspberry Pi 4
- Pi-specific: swap disable, GPU memory split, USB SSD migration, watchdog
- Systemd services with auto-restart and log rotation
- Makefile with full command set
- Smoke test suite
