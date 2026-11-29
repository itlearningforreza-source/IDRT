# PRODUCT SCOPE (Phase 1)

What IDRT launches as a **public demo / public application**. No real funds. No guaranteed value.

## Product identity
IDRT is a transparent technology project. The token contract, if used, is named IDRC. **No claim of being a stablecoin with guaranteed rupiah backing.** No claim of regulatory approval, independent audit, or reserve verification.

## Layer 1 — Public Website (implemented, no-build)
- `/` home, `/about`, `/docs`, `/faq`, `/security`, `/status`, `/terms`, `/privacy`, `/risk-disclosure`, `/contact`.
- `/status` live checks `/api/v1/health*`. `/docs` user+dev+API+deployment. `/sitemap.xml`, `/robots.txt`. `/contact` form → API.
- Terms + privacy are **DRAFTS**, not legal advice; operator must get professional review. Risk disclosure present. No placeholder emails/URLs; no "audited/licensed/guaranteed/risk-free/fully backed" claims.

## Layer 2 — Public Application (implemented, no-build, browser-only)
- `/app` + `/app/dashboard`, `/app/account`, `/app/transactions`, `/app/settings`. `/app/login`, `/app/register`, `/app/forgot-password`.
- **Dashboard:** signed-in identity, API health, token info (if chain configured; honest fallback), recent activity. **Read-only** in public demo. No fake buttons. Clear empty/loading/error states.
- **Account:** email/username/optional address/roles/MFA/created. No keys/seed. **Transactions:** ledger entries, honest empty. **Settings:** change password, MFA, sign-out-everywhere, API keys.
- **Wallet interface:** NOT offered in the public demo. No private key, no seed phrase, no signing in browser. On-chain reads need operator-configured RPC + verified contract. Wallet-based auth, if added, would use SIWE-style nonce/expiry/domain/chain/replay. NOT implemented here.
- **No deposit / withdrawal / balance-mutation / redemption / transfer-to-fiat** in public UI. No real funds.

## Layer 3 — Developer Platform (implemented)
- Versioned `/api/v1`. OpenAPI `/api-docs` + `/openapi.json` (non-production). Auth (JWT + API key). Rate limits. Error schema. Strict validation. Idempotency. No floats for money. `docs/LAUNCH/API_SECURITY.md`, `docs/LAUNCH/DATABASE_AND_LEDGER.md`. No SDK package; examples via curl in `/docs`.
- **Not claimed:** per-key usage dashboards; API-key usage monitoring beyond `last_used_at`; `X-API-Key` scope enforcement per-route (keys store scopes; route enforcement partial — see API_SECURITY known limits).

## Layer 4 — Blockchain (separated; NOT production)
- **Local** (anvil/local RPC + local deploy), **testnet** (e.g. Sepolia/Amoy via `CHAINS` env), **production network** (NOT configured, NOT deployed). Never mixed. **No mainnet deployment.**
- Contracts: IDRCToken, BridgeVault, BridgeRelayer, ProofOfReserve, MultisigWallet, UUPSProxy, ProxyAdmin, AccessControl. 161 Foundry tests + fuzz + invariants + Slither. **Not independently audited.**
- Bridge/oracle services (`services/bridge`,`services/oracle`) exist; **not enabled**; require secure relayer key + finality + trusted remotes + verification before any use.

## Layer 5 — Financial Infrastructure (DISABLED BY DEFAULT; BLOCKED)
Everything below is **disabled** and a **BLOCKER** until security + legal + reserve + operational + independent-audit preconditions are met and verified:
- Stablecoin issuance / minting / burning for public users; 1:1 peg guarantee; reserve backing claims.
- Fiat deposits; fiat redemption / withdrawal; money transmission; custody; bridging; fee revenue; real settlement.
- KYC/AML/sanctions for real funds; regulatory reporting.

**Operator:** the entity deploying this software. No specific company/jurisdiction/email asserted. Support via `/contact`. Risk: see `/risk-disclosure`. Limits: no real funds; no guaranteed backing; no independent audit; legal unverified; uptime not guaranteed.
