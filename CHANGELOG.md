# Changelog

## v0.5.0

- M0: project setup, PostgreSQL + PostGIS on the local PC, Alembic, test harness, README.
- M1: database schema, roles (`sawahku_owner`, `sawahku_app`), reference seed data.
- M2: accounts: registration, login (one step for farmers, WhatsApp code for Mitra Industri), sessions, rate limits, audit log.
- M3: processing: GeoTIFF and JPEG intake, metadata, tiled Pix2Pix inference, classification, area, worker queue.
- M4: API: fields and plots, import and export, groups, analyses, drift, dashboard, field insight.
- M5: Indonesian screens: public, legal and auth pages, app shell, dashboard, Lahan, Unggah, groups, admin.
- M6: hardening and hand-over: security headers and CSP, Origin check, body limits, no existence oracle, uniform forgot-password answer, housekeeping, ruff and pip-audit gates, CI, `deploy/` files, traceability, runbook and ADRs.
