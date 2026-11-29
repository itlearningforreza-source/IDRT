# ARCHITECTURE (Phase 2)

Lean, modular monolith. No microservices. No overengineering. Secure by default. Cost-efficient.

## 1. Overview

```
Browser (no-build frontend)
   | HTTPS (reverse proxy: Caddy/nginx; TLS)
   v
+-----------------------------+
| FastAPI app (single service)|
|  middleware: TrustedHost,   |
|  CORS, CSRF-origin, size,   |
|  rate-limit, idempotency,   |
|  correlation, secure-hdr    |
|  routers (api/v1)           |
|  auth + RBAC                |
|  services (token/ledger...) |
+--------------+--------------+
   |                 |
   v                 v
PostgreSQL       Redis (optional; in-mem fallback)
(Alembic)        rate-limit + idempotency
   |
   v (optional, operator-configured, NOT mainnet)
EVM node (local/testnet) -> contracts (read; gated writes via roles)
```

## 2. Component boundaries
- `frontend/` no-build static; talks only to `/api/v1`; no secrets; no keys.
- `services/api/main.py` app + middleware + routers; `services/api/auth.py`; `services/api/database.py`; `services/api/services/*`; `services/api/routers/*`; `services/api/blockchain*.py`.
- `idrc/` pure Python reference; `contracts/` Solidity; not coupled to API.
- `services/bridge|oracle|indexer|compliance` separate optional workers (not enabled; partially wired; see honesty).

## 3. Data flow
User -> TLS proxy -> middleware -> router (validate) -> auth/RBAC -> service -> DB (transaction) -> response (no secrets) -> audit. Money integer smallest units / Decimal. No floats.

## 4. Authentication flow
Register (bcrypt, no role) -> login (verify + lockout + optional TOTP MFA) -> JWT access+refresh (`sub=user.id`,`ver`,`roles`,`exp`,`iat`,`type`). `Authorization: Bearer`. Revocation via `token_version`. Logout/all. Refresh re-checks version. API key `X-API-Key` -> SHA-256 hash match. `get_current_user` -> `request.state`. RBAC `require_*`. Identity never from `caller`/`admin`/`role` request fields. Privileged MFA `MFA_REQUIRED_FOR_PRIVILEGED`. Password reset token (hashed, TTL, single-use). CSRF: bearer (not ambient cookie) + Origin check + SameSite + CORS. Secure headers. No secrets logged. No keys stored.

## 5. Transaction flow
**Public demo: read-only; no real funds.** On-chain (operator/testnet only): user signs externally; relayer calls contract with verified role; contract checks auth/pause/blacklist/cap/reentrancy; events indexed; off-chain double-entry ledger `DRAFT->POSTED->REVERSED`, hash-chained `prev_hash`, reconciliation + snapshots; idempotency keys; unique constraints; **not enabled for public funds**. Honest empty states. No arbitrary `caller`.

## 6. Failure scenarios
- DB down -> 503-style error; no data loss; readiness `not_ready`. - Redis down -> in-memory rate-limit fallback. - Chain down/not configured -> token endpoints honest error; app still boots. - Auth failure -> 401/403; lockout; no user enum. - Malformed input -> 422. - Rate limit -> 429. - Oversized -> 413. - Unknown -> 500 no stack in prod + `X-Correlation-ID`. - Restart -> persisted Postgres; `token_version`; no in-memory financial state. - Duplicate request -> idempotency + unique constraints. - Upgrade -> gated UPGRADER_ROLE + proxiableUUID; no unauthorized upgrade. - Backup restore -> tested. - Provider unavailable -> graceful. - Migration -> Alembic; no silent schema drift in prod.

## 7. Deployment architecture
Single container (root `Dockerfile`, non-root, no secrets in image, read-only FS) + PostgreSQL + Redis + reverse proxy HTTPS + one-shot `alembic upgrade head`. `docker-compose.production.yml`. k8s manifests + external secrets (not mainnet). Environments separated (dev/staging/prod; local/testnet/mainnet chains separate). CI `.github/workflows`. See `docs/LAUNCH/DEPLOYMENT.md`. NOT deployed here.

## 8. External dependencies
PostgreSQL; Redis(optional); Python libs (fastapi, sqlalchemy, web3, bcrypt, jose, pyotp...); Foundry/OpenZeppelin(contracts); EVM node RPC (optional testnet); Sentry(optional); SMTP/email(operator); Docker registry; reverse proxy; backup target; secret manager. No unnecessary microservices.

## 9. Security boundaries
Untrusted: client, request data, headers, uploaded data, external chain events, provider responses. Boundary at middleware + validation + auth/RBAC + DB constraints + contract checks. No trust of `caller`/`admin`/`role`/balance/amount/signature-status. Secrets only server-side env/secret-manager. CORS/TrustedHost. Rate limit. No secret in logs. DB not exposed. Container non-root. No arbitrary delegatecall. No mainnet. See `docs/LAUNCH/SECURITY_AUDIT.md`.
