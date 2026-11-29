# DEPLOYMENT (Phase 10) — REPRODUCIBLE; NOT ACTUALLY DEPLOYED HERE

Simple, cheap, reliable. Single container + PostgreSQL + Redis + HTTPS reverse proxy. No microservices. No secrets in image/git. **No mainnet. NOT deployed publicly in this environment; no URL.** 

## Choices
- **Container** (root `Dockerfile`, multi-stage, non-root, read-only, no secrets) on any host. 
- **PostgreSQL** (managed or self-hosted; not exposed). **Redis** (managed/self; not exposed; optional fallback). **Caddy/nginx** reverse proxy **HTTPS**. **DNS** + domain (operator). **CDN** optional for `/assets`. **Backups** encrypted + offsite. **Secret manager**. k8s manifests + ExternalSecret alternative. 

## Prerequisites (external blockers; NOT fabricated)
- Domain + DNS A/AAAA + TLS cert (Caddy auto-ACME needs `SITE_ADDRESS`,`ACME_EMAIL`). 
- Server/cluster with Docker + resources. 
- Secrets (see below) from secret manager / `.env.production` (not committed). 
- PostgreSQL + Redis. 
- Optional Sentry DSN; optional SMTP. 
- **No payment provider / no mainnet / no KYC provider** for this demo. 

## Secrets (NOT in repo/image/logs)
`JWT_SECRET_KEY` (≥32 random, **required prod**), `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `DATABASE_URL`, `REDIS_URL`, `SENTRY_DSN`, `SITE_URL`, `CORS_ORIGINS`, `ALLOWED_HOSTS`, `SUPPORT_EMAIL`, `SITE_ADDRESS`, `ACME_EMAIL`, backup keys. `.env.production` git-ignored. No placeholders as real. See `.env.production.template`. 

## Repeatable procedure
```bash
cp .env.production.template .env.production   # fill real secrets; NOT committed
# create app secret in your secret manager; reference it
docker compose -f docker-compose.production.yml pull
docker compose -f docker-compose.production.yml build
docker compose -f docker-compose.production.yml up -d db redis
# migrate (one-shot; also runs as `migrate` service)
docker compose -f docker-compose.production.yml run --rm migrate
docker compose -f docker-compose.production.yml up -d app caddy
# verify
curl -fsS https://YOUR_DOMAIN/api/v1/health/ready
curl -fsS https://YOUR_DOMAIN/api/v1/health/live
```
**Alembic migrations** `cd services/api && alembic upgrade head`. **`AUTO_CREATE_TABLES=false` prod.** 

## Health checks
`/api/v1/health`, `/api/v1/health/ready`, `/api/v1/health/live`, `/health*`. Container `HEALTHCHECK`. 

## Reverse proxy / HTTPS / firewall
Caddy auto-HTTPS (`docker/Caddyfile`) or nginx (`docker/nginx`). `Strict-Transport-Security`. Only 80/443 public; DB/Redis on private network; `no-new-privileges`; `cap_drop`. Firewall (ufw/nftables/security groups) operator. 

## Rollback
- **App:** redeploy previous image tag; container immutable. 
- **DB:** restore encrypted backup (`scripts/backup/restore.sh`); `alembic downgrade` where safe; **backup before migrate**. 
- **Contracts (if ever; NOT enabled):** UUPS gated; no mainnet. 
CI separates dev/preview/staging/prod. Production deploy gated on CI green; no prod from PR. 

## Development / staging / production separation
dev (local, no real funds) / staging (testnet chains, staging DB, no real funds) / production (no real funds for demo; NOT real financial ops). Blockchain local/testnet/prod separated. 

## Backups & monitoring
See `docs/LAUNCH/BACKUP_AND_RECOVERY.md`, `docs/LAUNCH/OPERATIONS.md`. 

## NOT claimed
Deployed, public URL, domain, TLS issued, prod secrets, uptime, independent audit, mainnet. **NOT actually deployed.**
