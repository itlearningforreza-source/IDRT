# BACKUP & DISASTER RECOVERY (Phase 14)

## Automated backup
`scripts/backup/backup.sh`. PostgreSQL `pg_dump`. **Encrypted at rest** (age or gpg; refuses unencrypted). `umask 077`. **Retention** `BACKUP_RETENTION_DAYS`. **Offsite** `rclone` `OFFSITE_REMOTE`. Recommended schedule: nightly + before migrations. `systemd`/`cron` snippet in `docs/LAUNCH/OPERATIONS.md`. No secrets in logs. 

## Backup encryption & key management
age keypair OR gpg recipient; identity kept offline/KMS, **not** in repo/image. Encrypted backups. 

## Restore
`scripts/backup/restore.sh` (interactive confirm). Non-interactive `test-restore.sh`. 

## Restore test (EVIDENCE)
Ran in this environment: source `idrc` -> encrypted gpg -> restored into scratch `idrc_restore_test`. **17 public tables restored; PASS.** (Local scratch DB dropped after.) Timestamp 2026-11-29. Not a guarantee for every future schema.

## RPO / RTO (documented targets; NOT a guaranteed SLA)
- **RPO:** ≤24h (nightly) + WAL/point-in-time recommended in production; aim tighter with PITR. 
- **RTO:** ≤1h for DB restore + app start on healthy infra (target; not measured at scale). 
- Backup frequency: nightly + pre-migration. Retention 30 days (config). 

## Recovery steps
1. Provision clean PostgreSQL + app container (same version). 2. Provide secrets via secret manager. 3. Restore latest encrypted backup (decrypt with offline key). 4. `alembic upgrade head`. 5. `alembic check`. 6. Verify `/api/v1/health/ready` + `/api/v1/ledger/health`. 7. Redis can be empty (rate-limit/idempotency reset). 8. Smoke test. 

## Incident response
See `docs/LAUNCH/OPERATIONS.md`. Classify; contain (pause contract if on-chain; disable feature flag; rotate secrets; `token_version` bump); preserve evidence; don't hide; restore; verify; postmortem. **No claim of zero risk.** 

## Responsible operator
The deploying organization. NOT assigned here. Requires ops ownership + on-call + secret custody + backup key custody.

## Known honest limits
Restore tested locally once; not a continuous DR drill; PITR/WAL = operator; offsite key custody = operator; RPO/RTO targets not measured at scale.
