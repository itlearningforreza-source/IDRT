# USER GUIDE (Phase 15)

## What is IDRT?
A transparent technology project. **Public demo. No real funds. No guaranteed value.** Not a guaranteed rupiah stablecoin. Not regulator-approved. Not independently audited. See `/risk-disclosure`.

## Getting started
1. Open the site in a modern browser. **No development tools, no wallet, no seed phrase.** 
2. `/app` dashboard. Create an account `/app/register` (email + password ≥12). Sign in `/app/login`. 
3. Public pages `/`, `/about`, `/docs`, `/faq`, `/security`, `/status`, `/terms`, `/privacy`, `/risk-disclosure`, `/contact`. 

## Features
- **Dashboard** (`/app`,`/app/dashboard`): identity, API health, token info if chain configured, recent activity. Read-only demo. 
- **Account** (`/app/account`). **Transactions** (`/app/transactions`, ledger, honest empty). **Settings** (`/app/settings`): change password, MFA, sign-out-everywhere, API keys. 
- **No real funds; no deposit/withdrawal/redemption/transfer-to-fiat.**

## Account security
Strong unique password; enable TOTP MFA; recognize phishing; never share password; **never share seed phrase/private keys**; review sessions; sign-out-everywhere; report suspicious. 

## Wallet safety
No wallet required. If on-chain use is added, verify domains/chains; don't sign unknown; keep keys in a reputable wallet; IDRT never asks for keys. 

## Troubleshooting
- **Login fails:** check email/password; account locked 15m after 5 attempts; MFA code time sync; try reset. 
- **No token info:** no chain RPC+contract configured; not a funds issue. 
- **Transaction pending/empty:** nothing in ledger; no real funds; check `/status`. 
- **Network error:** check connection + `/status`; retry; `X-Correlation-ID`. 
- **Rate limited:** 429; wait `Retry-After`. 
- **Contact:** `/contact`; security via `/security`. 

## Limitations
Public demo; no real funds; no guaranteed backing; no independent audit; legal unverified; on-chain needs operator config; uptime not guaranteed; no email provider in demo; no wallet in demo.

## FAQ
See `/faq`. 

## API
`/docs`, `/api-docs`, `docs/LAUNCH/API_SECURITY.md`. 
