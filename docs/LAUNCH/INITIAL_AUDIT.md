# INITIAL AUDIT (Phase 0 baseline)

Date: 2026-11-29. Method: full repository inventory + actual build/test runs in this environment.
Honesty: only claims backed by evidence below. Status vocabulary: VERIFIED, FUNCTIONAL, PARTIAL, BROKEN, MISSING, NOT VERIFIED, BLOCKED.

## Baseline actually measured

- `forge build`: compiles.
- `forge test`: **161 passed / 0 failed** (10 suites) AFTER fixes. NOTE: on a clean checkout at HEAD WITHOUT user WIP + my fixes, baseline was **17 failing** (ProofOfReserve signature-format bug `abi.decode` vs packed ECDSA, MultisigWallet self-call `onlyOwner` bug, AccessControl test harness, ProofOfReserveInvariant fuzz off-by-one). README's claim "162 + 159 = 321 passing" did **not** match reality.
- `python -m pytest tests/`: **178 passed** (159 existing + 19 new API integration). NOTE: app **could not even import** at baseline (`NameError: date`, broken `.indexer`, `from .config` in middleware, missing `sentry_sdk`/`prometheus-fastapi-instrumentator`/`web3`, `geth_poa_middleware`, `BlacklistRequest`, broken `require_admin`, API-key bcrypt-equality bug, JWT random secret, unauthenticated ledger).
- Slither: **61 results, 0 Critical, no `controlled-delegatecall`, no `unprotected-upgrade`, no `selfdestruct`, no `tx-origin`** after fixes (advisory; many low/info).
- Docker image `idrt:local`: builds; container boots; `/api/v1/health` + `/` 200. DB migration `alembic upgrade head` creates 16 tables on PostgreSQL 18. **Restore test PASS** (gpg-encrypted pg_dump -> scratch DB, 17 tables).
- No independent audit, no mainnet, no real funds. NOT VERIFIED legal/reserve.

## Component inventory

| Komponen | Kondisi | Status | Risiko | Tindakan |
|---|---|---|---|---|
| Frontend | No-build static public site + app; responsive; reserved previously **MISSING** | FUNCTIONAL | Not a framework SPA; relies on API; no E2E browser tests run here | Pages added; a11y/RWD reviewed; no false buttons; `sitemap`,`robots`; E2E pending |
| Backend | FastAPI; could not import at baseline | FUNCTIONAL | Blockchain endpoints require live RPC+contract; email/SMTP not wired | Fixed imports/bugs; auth+RBAC; secure headers; rate limit; `ledger` included; contact |
| API | versioned `/api/v1`; OpenAPI `/api-docs` (dev); previously partly broken + unauthenticated ledger | FUNCTIONAL | token/reserve/bridge need chain; multisig relaying not hardened end-to-end | schemas; auth; RBAC; rate limits; idempotency; CSRF; CORS; size; timeouts; error shape; docs |
| Database | PostgreSQL; **Alembic baseline migration did NOT match models**; `init_db` auto-created | FUNCTIONAL | no backup automation in-repo before; no restore test before | proper Alembic `001`; `AUTO_CREATE_TABLES` off in prod; constraints/FKs/unique; encrypted backup + **restore test PASS**; audit log; ledger |
| Smart contracts | Solidity; 17 failing tests at baseline | FUNCTIONAL | not independently audited; upgrade flow reworked; no mainnet | 161 tests; fuzz; invariants; Slither; access control; pause; reentrancy; supply cap; low-s; replay; multisig; oracle; **no mainnet** |
| Security | internal only; secrets risks (committed k8s `secret.yaml`, random JWT fallback, API-key bug) | PARTIAL | no independent audit; CSRF/origin; secrets | headers; CSP; HSTS; CORS; rate limit; auth hardening; MFA; secrets out of git; `.env` ignored; no secrets in image; CI secret scan; see SECURITY_AUDIT |
| Authentication | previously **MISSING router**; `require_admin` broken; API-key broken; JWT random | FUNCTIONAL | email delivery not wired; MFA enrollment requires auth app | register/login/refresh/logout; revocation; lockout; bcrypt; TOTP MFA; API keys (SHA-256, once); password reset; no user enumeration |
| Deployment | k8s + docker present but inconsistent; production **NOT actually deployed** | PARTIAL | no public URL; no domain/TLS/DNS; no prod secrets | root `Dockerfile`; `docker-compose.production.yml`; Caddy/nginx; migrations; **NOT deployed**; `docs/LAUNCH/DEPLOYMENT.md` |
| Monitoring | Prometheus metrics; `/health*`; Sentry optional; logs | PARTIAL | no live alerting; no uptime monitor configured | `/metrics`; health; structured logs; no secrets in logs; alerts doc; not wired to on-call |
| Testing | Foundry+pytest; README over-claimed | FUNCTIONAL | no browser E2E/perf/failure tests run here; mypy advisory | 161+178; fuzz; invariant; API tests; restore test; honest `TEST_REPORT.md`; gaps listed |
| Documentation | many pre-existing docs; README false claims | FUNCTIONAL | legal drafts not reviewed; some old docs may conflict | README corrected; `docs/LAUNCH/*`; honest scope; legal **not verified** |
| Compliance | KYC/AML service exists; README over-claimed | PARTIAL | **BLOCKER** regulatory/legal unverified | `LEGAL_AND_COMPLIANCE.md`; no license claim; no public financial ops; professional counsel required |

## Critical findings fixed (this effort)

1. App would not import (`NameError: date`, `.indexer`, `from .config`, missing deps). → fixed.
2. `require_admin`/`require_*` returned un-awaited coroutine. → rewritten sync + `_has_role`.
3. API-key auth impossible (`key_hash == bcrypt(api_key)`). → deterministic SHA-256.
4. JWT `SECRET_KEY = os.getenv(..., secrets.token_urlsafe(32))`. → require strong key in production.
5. Ledger (financial!) endpoints **unauthenticated**. → auth + admin.
6. ProofOfReserve `submitAttestation` **always reverted** (`abi.decode` packed-65 vs 96 + length). → packed r‖s‖v parse + `ecrecover`.
7. MultisigWallet self-calls **always reverted** (`address(this).call` + `onlyOwner`). → whitelisted internal safe self-calls.
8. Custom UUPSProxy `_authorizeUpgrade` **controlled-delegatecall** + **not authorized** + IDRCToken lacks external `authorizeUpgrade`. → `onlyUpgrader` + proxiableUUID + no delegatecall; no unauthorized upgrade.
9. Login-lockout not persisted (rollback on raise). → commit before raise.
10. Alembic baseline **didn't match** models + middleware `from .config`. → regenerated baseline + `..config`.
11. README false claims (production-ready, audited, licensed, 321 passing, placeholder emails/URLs, mainnet). → corrected.
12. Committed `k8s/base/secret.yaml` placeholder secrets + placeholder URLs + `ORACLE_PRIVATE_KEY`. → removed, `.example`, external secrets.

## Known honest limits / blockers

- NOT deployed publicly. No URL. No domain/DNS/TLS provisioned. (External.)
- No independent security audit, no formal verification run, no mainnet. (External.)
- No regulatory/legal review; Indonesian + global status UNVERIFIED; **real financial ops disabled**. (Legal.)
- No real reserve verification; not guaranteed backing.
- Email/SMTP provider not wired (contact stored; password-reset token delivery = operator). (Config.)
- Redis optional; in-memory fallback single-instance. Production should use Redis.
- Blockchain endpoints require operator-configured RPC + verified deployed contracts on a chosen testnet/local; otherwise honest error.
- Pre-existing WIP (user) in `contracts/multisig`, `contracts/token`, `test`, `lib` preserved; integrated.
