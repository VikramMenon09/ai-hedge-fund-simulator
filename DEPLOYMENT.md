# DEPLOYMENT

**Status: local only. Not deployed. No repository pushed.** Both need the user's authorization.

## Local

`./run.sh` (see `README.md`). Ports 8101 (API) and 5101 (UI).

## If deployment is authorized later

- The app has no authentication and uses an unofficial price source whose terms do not allow redistribution, so a public deployment is not appropriate as it stands. A private deployment (behind the host's access control) would need: authentication, the server bound behind a reverse proxy with HTTPS, a persistent volume for the SQLite file, and `npm run build` output served as static files.
- `Dockerfile` (backend only) is written but **untested**: there is no Docker on the build machine.
- No hosting provider's pricing or limits have been checked.

## Versioning

Backend version `0.1.0` (reported by `/api/health`). Database schema version 1, tracked in the `schema_version` table with ordered migrations in `backend/app/db.py`.
