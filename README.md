# IDRT

> Transparent, security-first technology project. **Public demo.** No real funds. No guaranteed rupiah backing.

IDRT combines a public website + application, a FastAPI backend, a double-entry ledger, optional Solidity contracts, reproducible deployment, CI, monitoring, and backups. It is **not** a guaranteed stablecoin, **not** a regulatory license, **not** independently audited, and **does not accept real funds**.

**Honest status:** see `docs/LAUNCH/` — `INITIAL_AUDIT.md`, `PRODUCT_SCOPE.md`, `SECURITY_AUDIT.md`, `LEGAL_AND_COMPLIANCE.md`, `TEST_REPORT.md`, `LAUNCH_CHECKLIST.md`, `GO_NO_GO.md`, `LAUNCH_SUMMARY.md`. Nothing here claims production readiness for real financial operations.

**Launch decision (from `GO_NO_GO.md`):**
- **GO — PUBLIC DEMO:** Conditional (technical readiness; requires external deploy + HTTPS + secrets)
- **GO — PUBLIC APPLICATION:** Not asserted without production deployment + ops + monitoring + legal review
- **NO-GO — REAL FINANCIAL OPERATIONS:** Blocked by independent audit, legal review, reserve verification, custody security, operational controls

## What's in this repo

- `frontend/` — no-build public website + app (responsive, accessible). Public: `/`, `/about`, `/docs`, `/faq`, `/security`, `/status`, `/terms`, `/privacy`, `/risk-disclosure`, `/contact`. App: `/app`, `/app/dashboard`, `/app/account`, `/app/transactions`, `/app/settings`, `/app/login`, `/app/register`.
- `services/api/` — FastAPI. Auth (JWT, sessions, lockout, TOTP MFA, API keys, password reset), RBAC, rate limiting, idempotency, CORS, secure headers, CSRF defense, request-size limits, structured logs, Prometheus `/metrics`, `/api/v1/health*`, versioned `/api/v1/*`, double-entry `/api/v1/ledger/*`. API docs `/api-docs`.
- `services/api/alembic/` — proper DB migrations (PostgreSQL). `services/api/database.py` — SQLAlchemy models.
- `idrc/` — Python reference implementation + simulation.
- `contracts/` — Solidity 0.8.x. `IDRCToken`, `BridgeVault`, `BridgeRelayer`, `ProofOfReserve`, `MultisigWallet`, `UUPSProxy`, `ProxyAdmin`, OpenZeppelin `AccessControl` (with `contracts/interfaces/IAccessControl.sol`). **Not deployed to any production network. No mainnet deployment.**
- `test/` + `tests/` — Foundry + pytest. `scripts/` + `docker/` + `k8s/` + `.github/workflows/` — reproducible infra. `scripts/backup/` — encrypted backup + restore test.

## Important honesty notes

- The token contract, if used, is **not** represented as a guaranteed 1:1 rupiah-backed instrument. Reserve mechanisms are **not independently verified**. "Proof of reserve" tooling ≠ backing.
- **No deposit / withdrawal / redemption / issuance / custody / bridging / fiat settlement** is offered on this public demo. Financial infrastructure would be **disabled by default** and require security + legal + reserve + operational + independent-audit preconditions.
- **No independent audit.** Internal tests + Slither are not a third-party audit.
- **No regulatory approval** is claimed. Legal status incl. Indonesia is unverified pending counsel. See `docs/LAUNCH/LEGAL_AND_COMPLIANCE.md`.
- No secrets in Git, image, frontend, logs. No private keys / seed phrases requested or stored.
- Blockchain environments are separated: local / testnet / production. **No mainnet deployment.**

## Quick start (no dev tools needed for the public demo)

The app is a no-build static frontend served by the API. Run the API (below) and open the URL.

## Recent fixes (Dec 2026)

- Fixed 4 failing EIP-2612 Permit tests by correcting custom error matching with `abi.encodeWithSelector`
- Fixed backup/restore script for PostgreSQL 16 compatibility (filtered `transaction_timeout` from pg_dump)
- Applied `forge fmt` across all 27 Solidity files for consistent formatting

## Run locally (developers)

### Prerequisites
- Python ≥ 3.11 (3.12 recommended) — not required for end users
- PostgreSQL 16 (production) or SQLite (tests); Redis (optional; in-memory fallback)
- Foundry ≥ 1.9.0 for contracts (optional)

### API
```bash
python -m venv .venv && . .venv/bin/activate
pip install -r services/requirements.txt
cp .env.development.template .env

export DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/idrt
export JWT_SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')
export ENVIRONMENT=development
export REDIS_URL=redis://localhost:6379/0

# migrate
cd services/api && alembic upgrade head && cd ../..
# run
python -m uvicorn services.api.main:app --host 127.0.0.1 --port 8000
# open http://127.0.0.1:8000  (API docs http://127.0.0.1:8000/api-docs)
```

### Tests
```bash
python -m pytest tests/ -q          # 178 passed incl. API integration
forge build && forge test -vvv      # 164 passed Foundry tests (unit + fuzz + invariant)
forge test --fuzz-runs 1000
slither contracts/ --filter-paths "lib/,test/,script/"   # 0 Critical, 0 High
```

## Production
See `docs/LAUNCH/DEPLOYMENT.md`, `docs/LAUNCH/BACKUP_AND_RECOVERY.md`, `docs/LAUNCH/OPERATIONS.md`. Root `Dockerfile`, `docker-compose.production.yml`, Caddy/nginx reverse proxy, HTTPS, least-privilege CI, external secrets, encrypted backups + restore test, monitoring.

## Security
See `SECURITY.md`, `docs/LAUNCH/SECURITY_AUDIT.md`, `docs/LAUNCH/API_SECURITY.md`. Report issues via `/contact`. **No claim of 100% security or independent audit.**

## Contributing
`CONTRIBUTING.md`. Conventional Commits. No feature before core is safe. No disabling tests/validation.

## License
MIT (see `LICENSE`). Provided "as is", no warranty, no financial guarantee.
