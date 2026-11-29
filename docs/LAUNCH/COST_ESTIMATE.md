# COST ESTIMATE (Phase 26) — REALISTIC; VERIFY CURRENT PRICES

**Not a quote.** Region/currency not assumed. Financial-infrastructure costs excluded (not active). 

## Minimum public-demo cost (order of magnitude; VERIFY)
| Item | Minimum demo | Notes |
|---|---|---|
| Domain | ~10-30/yr | required for public URL; not provisioned |
| Server/VM (1-2 vCPU, 2-4GB) | ~5-25/mo | or managed PaaS; root Dockerfile |
| Database PostgreSQL | 0 (same VM) or ~15-50/mo managed | managed recommended prod; backups |
| Redis | 0 (in-memory fallback) or ~10-30/mo managed | prod recommended |
| Storage/backup | ~1-5/mo | encrypted offsite |
| TLS | 0 (Caddy/Let's Encrypt) | proxy |
| Monitoring | 0 (self Prometheus+Grafana) or paid | Sentry optional paid |
| Email | 0 (none wired) or ~5-20/mo | SMTP provider |
| CI | 0 GitHub Actions minutes within free tier | verify |
| **Total minimum demo** | **~$20-150/mo + domain** | verify |

## Public application cost
Adds managed DB/Redis, more compute, monitoring/alerting, backup, secret manager, on-call, possible CDN, email. ~$100-500/mo order. Verify.

## Financial infrastructure cost (NOT active; illustrative; would require legal/audit)
Independent audits (tens-hundreds k+), legal, KYC/AML providers, custody, insurance, compliance ops, multisig, oracle relayer keys/HSM, monitoring, reserve ops, accounting. **Not estimated as available; BLOCKED.** 

## Maintenance
Security updates, dependency audit, DB backups/restore tests, on-call, docs. Ongoing. **Low maintenance goal; not zero.** 

## NOT claimed
No real invoice; prices need verification; no financial-infra quote.
