# DATABASE & LEDGER (Phase 5)

PostgreSQL 16 production. SQLAlchemy async. **Alembic migrations.** No direct balance mutation without reconciliation. Honest limits noted.

## Migrations
`services/api/alembic`. Baseline `001_initial_schema` builds schema **from `Base.metadata`** (single source of truth) so DB matches ORM. `alembic upgrade head`. **`init_db` does NOT `create_all` in production** (`AUTO_CREATE_TABLES` default false; true only for local/test). `env.py` correct. `alembic check`. NOT verified against every future migration here.

## Schema integrity
FKs; `ON DELETE`; unique; `CheckConstraint` (`ck_journal_line_one_sided`, `ck_journal_line_non_negative`); `UniqueConstraint` (e.g. `uq_journal_line_number`, `uq_reconciliation_date_type`, `uq_snapshot_date_type`, `uq_bridge_event`, `uq_multisig_confirmation`, token `tx_hash+log_index`, `key_hash`, `email`, `address`, `token_hash`); `server_default`; `Numeric(78,0)`. `users.token_version`, lockout, MFA. `password_reset_tokens`, `contact_submissions`. 

## Transactions
Unit-of-work; rollback on error; explicit commit before raising on lockout/revocation; ledger `SELECT FOR UPDATE`; isolation. 

## Audit trail
`audit_logs` (action,resource,ip,ua,success,ts). No secrets. Ledger append-only + `prev_hash`. 

## Double-entry ledger (financial integrity)
`accounts`,`journal_entries`(`DRAFT/POSTED/REVERSED`,`entry_number`,`prev_hash` hash-chain,`reference`),`journal_lines`(debit/credit, one-sided,non-negative),`reconciliations`,`financial_snapshots`. Debit==credit. Reversal not delete. Reconciliation + snapshots + `/ledger/health`. Unique transaction IDs. Status can't change arbitrarily. **No arbitrary balance writes.** **Public demo: no real funds; financial ops disabled.** 

## Data consistency / restart
Persisted Postgres. No in-memory financial truth. Redis only cache/ratelimit/idempotency. 

## Backup
`scripts/backup/backup.sh` (`pg_dump`+**age/gpg encryption**+retention+offsite). `restore.sh`. `test-restore.sh`. **Restore TEST PASS** (this environment, gpg, 17 tables). See `docs/LAUNCH/BACKUP_AND_RECOVERY.md`. 

## Recovery procedure
Restore encrypted dump into clean DB; `alembic upgrade head`; verify table count + `ledger/health`; point app. See backup doc. 

## Known honest limits
- Ledger service logic not fully adversarially tested; not independently audited. 
- Backup encryption requires operator key management; offsite requires config. 
- `Numeric` exact; app uses integer wei; conversions validated. 
- No reconciliation against real bank/on-chain in this demo. 
- PostgreSQL hardening (TLS, pgAudit, row-level) = operator; DB not exposed.
