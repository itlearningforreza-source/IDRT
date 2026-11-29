# API SECURITY (Phase 4)

Every endpoint: defined request/response schema, validation, auth requirement, authorization requirement, error behavior, rate limit, documentation. Honest exceptions noted.

## Auth & authorization
- `Authorization: Bearer <jwt>` OR `X-API-Key`. Identity from verified token; **never** `caller`/`admin`/`role` from body. `sub=user.id`. `token_version` revocation. RBAC `require_admin/require_minter/...`. `is_superuser` separate (server-set only).
- `caller` fields in token models (e.g. `PauseRequest.caller`, `BlacklistRequest.caller`) are **not** trusted: token router derives `caller` from `current_user`. **NOTE:** token router currently uses `current_user.address` for on-chain `caller`; on-chain role still checked by contract. Public financial ops disabled.
- Privileged MFA `MFA_REQUIRED_FOR_PRIVILEGED`. Lockout. No user enumeration. `WWW-Authenticate`. No secrets in responses. 401 vs 403.

## Input validation
Pydantic v2. `AddressStr` checksum. `IDRCAmount`/`WeiAmount` **integer smallest units / fixed-precision Decimal; NO floating point** for money. `gt/ge`, `min_length`, `max_length`, `pattern`. Unknown fields. `Content-Length` limit `MAX_REQUEST_BODY_BYTES`. CORS allowlist. TrustedHost. `X-Correlation-ID`. **Timeouts** on outbound (web3/httpx) + request. 

## Output validation
`response_model`. No ORM objects leaked. `no-store`. Secure headers. No stack traces prod. Consistent `{"error","status_code"}`. 

## Rate limiting
Sliding-window per IP/user/key; `429`+`Retry-After`; `X-RateLimit-*`; Redis + in-memory fallback; **stricter on auth** (login 5/5m, register 3/h, refresh 10/5m); health/metrics exempt. Login lockout (5→15m). Request-size. 

## Idempotency
`IdempotencyMiddleware` for financial ops (`X-Idempotency-Key`), Redis-backed; DB unique constraints; duplicate request -> no duplicate financial op. Public demo has no real financial ops.

## CORS / CSRF
CORS allowlist (not `*` w/ credentials). **CSRF:** bearer (not ambient cookie) + `OriginCheckMiddleware` (reject cross-origin unsafe) + `SameSite` + `Origin/Referer` check + no cookie auth. 

## API versioning
`/api/v1`. Stable additive changes. `/api-docs`+`/openapi.json` non-prod. 

## Secure headers
CSP, HSTS(prod/https), `X-Content-Type-Options`, `X-Frame-Options DENY`, `Referrer-Policy`, `Permissions-Policy`, COOP/CORP, `no-store`. 

## Decimal-safe money
No `float`. Integer wei/smallest units; `Decimal`. Reserve/exchange-rate fixed precision. No arithmetic on unvalidated amounts. 

## Database transactions
`get_session` commit/rollback; explicit commits before raising on security-critical paths; FKs/unique/check; `SELECT ... FOR UPDATE` where needed in ledger. 

## No trust
Not trusting `caller`,`admin`,`role`,balance,amount,signature-status,transaction-status-from-frontend,wallet-address-without-validation. On-chain signature verified by contract; API key verified; JWT verified. 

## Known honest limits
- On-chain token/reserve/bridge endpoints require configured RPC+contract; otherwise honest error. 
- API-key `scopes` stored; per-route scope enforcement partial. 
- `last_used_at` updated best-effort. 
- No per-key usage dashboard. 
- Email/SMTP not wired. 
- WebSocket `/ws` echo; **not** a hardened event channel; documented. 
- `PauseRequest.caller` etc remain in schema for compatibility but are not trusted.

## References
`docs/LAUNCH/SECURITY_AUDIT.md`, `THREAT_MODEL.md`, `TRUST_BOUNDARY.md`.
