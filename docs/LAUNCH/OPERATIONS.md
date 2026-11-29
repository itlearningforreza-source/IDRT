# OPERATIONS (Phase 13)

## Observability
- **Logs:** structured; correlation id `X-Correlation-ID`; level; **no secrets/passwords/keys/tokens/seed/PII/payment**. stdout. 
- **Metrics:** Prometheus `/metrics`. App latency, request counts, error rate, 4xx/429/5xx. 
- **Health:** `/api/v1/health`, `/health/ready`, `/health/live`. 
- **Errors:** `X-Correlation-ID`; no stack in prod; 500 generic. Sentry optional. 
- **DB/CPU/mem/disk:** infra + Postgres `pg_stat`. 

## Minimum monitors + alerts (configure on-call; not wired here)
| Signal | Alert |
|---|---|
| API down / health fail | page |
| DB down / readiness fail | page |
| Disk near full | page |
| Memory critical | page |
| Abnormal error rate | page |
| Suspicious auth (lockouts, bursts) | page/notify |
| Privileged/unauthorized admin action (`audit_logs`) | page |
| Transaction anomaly / reconciliation diff | page (if financial enabled) |
| Backup failed / restore not tested | notify |

Prometheus + Grafana + Alertmanager skeleton in `docker/`. Not wired to PagerDuty/Slack here (external). 

## Scheduled backup
```cron
0 2 * * * DATABASE_URL=... BACKUP_DIR=/var/backups/idrt BACKUP_AGE_RECIPIENT=... OFFSITE_REMOTE=... /app/scripts/backup/backup.sh >> /var/log/idrt-backup.log 2>&1
```
Encrypted; retention; offsite. Restore tested (`scripts/backup/test-restore.sh`). 

## Incident response (summary; see `docs/LAUNCH/LEGAL_AND_COMPLIANCE` + repo `docs/runbooks`)
Detect -> classify -> contain (rotate `JWT_SECRET_KEY`, bump `token_version`, revoke keys, pause contract if applicable, disable feature, block IP) -> preserve logs/audit (no secrets) -> restore -> verify -> communicate -> postmortem. **Do not hide.** 

## Operator documentation
`docs/LAUNCH/*`, `docs/runbooks/*`, `DEPLOYMENT`, `BACKUP_AND_RECOVERY`, `OPERATIONS`, `SECURITY_AUDIT`. **Responsible operator = deployer.** 

## Not claimed
No live uptime, no SLA, no on-call wiring, no independent monitoring verification.
