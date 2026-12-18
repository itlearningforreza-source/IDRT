# PCFN Protocol Specification

**Version:** 0.1.0-draft  
**Status:** DRAFT — Not reviewed, not audited  
**Date:** 2026-12-18  

---

## 1. System Objectives

### 1.1 Primary Objectives

| Objective | Description | Measurable Target |
|-----------|-------------|-------------------|
| **Proof-Carrying Operations** | Every financial state transition carries a cryptographic proof verifiable by any party | 100% of state transitions produce a proof object |
| **Double-Entry Integrity** | Immutable journal with hash-chain integrity; every debit has a matching credit | Zero reconciliation differences at day-end |
| **Reserve Transparency** | On-chain reserve attestations with threshold signatures; off-chain audit trail | Daily attestation; < 24h staleness threshold |
| **Cross-Chain Safety** | Allowance-based lock (not approve); finality-aware relay; exposure limits | Zero unauthorized mint; reorg recovery < 5 min |
| **Regulatory Alignment** | KYC/AML hooks; audit logging; privacy-preserving selective disclosure | 100% audit trail coverage; GDPR-compliant data handling |

### 1.2 Non-Objectives (Explicitly Out of Scope)

| Non-Objective | Reason |
|---------------|--------|
| **Algorithmic stability / seigniorage** | IDRT is fully collateralized 1:1 with IDR fiat reserves |
| **General-purpose DeFi composability** | Focused on stablecoin issuance/redemption/bridge; not a lending/DEX platform |
| **Anonymous/untraceable transfers** | Regulated stablecoin requires KYC/AML; privacy is selective disclosure, not anonymity |
| **Multi-currency basket** | Single-currency (IDR) peg; multi-currency is a future phase |
| **On-chain governance voting** | Governance is multisig + timelock; no token-weighted voting |

---

## 2. Actors and Trust Assumptions

### 2.1 Actors

| Actor | On-Chain Role | Off-Chain Responsibility | Trust Level |
|-------|---------------|--------------------------|-------------|
| **Issuer** | `MINTER_ROLE`, `BURNER_ROLE` | Operates treasury; authorizes mint/burn after deposit/withdrawal verification | Trusted for authorization only; cannot mint without proof |
| **Oracle Set** | `ORACLE_ROLE` (threshold t-of-n) | Submits fiat reserve attestations; signs audit proofs | Partially trusted — threshold signatures; no single oracle controls state |
| **Relayer** | `RELAYER_ROLE` | Relays cross-chain messages; pays gas on destination | Untrusted — messages verified by `VERIFIER` contract |
| **Verifier** | Immutable contract | Verifies message authenticity, finality, allowlist, replay protection | Trusted code; upgradeable only via multisig timelock |
| **Auditor** | `AUDITOR_ROLE` (read-only) | Reviews proofs, attestations, reconciliation; publishes reports | Independent; read-only access |
| **Admin (Multisig)** | `DEFAULT_ADMIN_ROLE`, `UPGRADER_ROLE`, `PAUSER_ROLE`, `BLACKLISTER_ROLE` | Emergency pause, upgrades, blacklisting, role grants | M-of-N (configurable, default 3-of-5) with timelock |
| **User** | None (EOAs) | Deposits fiat, receives IDRT; redeems IDRT for fiat; bridges cross-chain | Untrusted; all operations require proofs |

### 2.2 Trust Assumptions

| Assumption | Mitigation |
|------------|------------|
| **Oracle threshold t ≥ n/2 + 1** | Configurable; default 3-of-5; requires quorum for attestation |
| **Multisig threshold m ≥ n/2 + 1** | Default 3-of-5; timelock (48h) on critical ops |
| **Bridge finality assumptions** | Configurable per chain (Ethereum: 12 blocks, Polygon: 256, BSC: 15); reorg monitoring up to 50 blocks |
| **Smart contract immutability** | UUPS proxy with `onlyUpgrader` + 48h timelock; `proxiableUUID` enforced |
| **Off-chain bank custody** | Not on-chain; legal agreements + audit proofs + daily reconciliation |
| **Indexer honesty** | Deterministic event processing; reorg rollback; auditable log |

---

## 3. Security Assumptions

### 3.1 Cryptographic Primitives

| Primitive | Algorithm | Parameters | Quantum-Agile Alternative |
|-----------|-----------|------------|---------------------------|
| **Signatures (ECDSA)** | secp256k1 | r || s || v (65 bytes) | Dilithium-3 (Module-Lattice) |
| **Signatures (Threshold)** | BLS12-381 | t-of-n aggregate sig | Threshold Dilithium (future) |
| **Hashing** | Keccak-256 | 32 bytes | SHA-3-256 (identical) |
| **Merkle Trees** | Keccak-256 | Binary, padded | Same |
| **Key Derivation** | HKDF-SHA256 | Salt + info | Same |
| **Encryption (off-chain)** | AES-256-GCM | 96-bit nonce | Same (symmetric unaffected) |

### 3.2 Threat Model (STRIDE)

| Threat | Asset | Mitigation |
|--------|-------|------------|
| **Spoofing** | Oracle signatures, relayer messages | Threshold sigs; message hash = `keccak256(srcChain || dstChain || nonce || sender || recipient || token || amount)` |
| **Tampering** | Journal entries, reserve balances | Hash-chain on journal entries; Merkle root commitments on snapshots |
| **Repudiation** | Audit logs, attestations | Immutable event logs; signed attestations with timestamp |
| **Information Disclosure** | User PII, reserve composition | Selective disclosure (ZK/KYC credentials); encrypted off-chain storage |
| **Denial of Service** | Bridge, mint/burn | Circuit breaker on reserve; rate limits; pause role |
| **Elevation of Privilege** | Admin roles, upgrade | Multisig timelock; `onlyUpgrader`; `proxiableUUID`; role separation |

---

## 4. Protocol Messages and Data Structures

### 4.1 Core Types (Solidity + Canonical JSON)

```solidity
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

struct DepositProof {
    uint256 depositId;           // Unique deposit identifier
    address user;                // Depositor address
    uint256 amountIdr;           // Amount in IDR (18 decimals = 1 IDR = 1e18)
    uint256 timestamp;           // Bank receipt timestamp
    bytes32 bankReceiptHash;     // Hash of bank receipt document
    bytes32 merkleRoot;          // Merkle root of deposit batch
    uint256 merkleIndex;         // Index in batch
    bytes32[] merkleProof;       // Merkle proof path
    bytes oracleSignature;       // Aggregate oracle signature
}

struct IssuanceProof {
    uint256 issuanceId;
    DepositProof depositProof;   // Embedded deposit proof
    address recipient;           // Token recipient
    uint256 amountIdr;           // Must equal depositProof.amountIdr
    uint256 nonce;               // Issuance nonce (prevents replay)
    bytes32 prevJournalHash;     // Hash of previous journal entry
    bytes minterSignature;       // Issuer signature
}

struct ReserveAttestation {
    uint256 attestationId;
    uint256 fiatBalanceIdr;      // Total fiat reserve (18 decimals)
    uint256 timestamp;           // Attestation timestamp
    uint256 validUntil;          // Staleness threshold (timestamp + maxStaleness)
    bytes32 merkleRoot;          // Merkle root of constituent balances
    bytes oracleAggregateSig;    // Threshold signature from oracle set
    uint256 oracleSetVersion;    // Version of oracle set used
}

struct LiabilityProof {
    uint256 snapshotId;
    uint256 totalSupply;         // On-chain totalSupply()
    uint256 fiatReserve;         // From latest ReserveAttestation
    uint256 pendingDeposits;     // Deposits not yet minted
    uint256 pendingWithdrawals;  // Burn requests not yet paid
    uint256 encumberedReserve;   // Reserved for pending ops
    uint256 collateralizationBps; // (fiatReserve * 10000) / totalSupply
    bytes32 journalHash;         // Hash of latest journal entry
    bytes auditorSignature;      // Auditor sign-off
}

struct RedemptionProof {
    uint256 redemptionId;
    address user;                // Redeemer
    uint256 amountIdr;           // Burn amount
    uint256 burnTxHash;          // On-chain burn transaction
    uint256 timestamp;           // Redemption request timestamp
    bytes32 payoutDetailsHash;   // Hash of bank payout instructions
    bytes burnerSignature;       // Issuer authorization
}

struct BridgeMessage {
    uint256 bridgeNonce;         // Monotonically increasing per source chain
    uint256 srcChainId;          // Source chain ID
    uint256 dstChainId;          // Destination chain ID
    address sender;              // Lock initiator
    address recipient;           // Mint recipient on destination
    address token;               // Token contract (must be allowlisted)
    uint256 amount;              // Amount to bridge
    uint256 timestamp;           // Lock timestamp
    bytes32 messageHash;         // Canonical hash for verification
}
```

### 4.2 Canonical JSON Serialization (for off-chain verification)

```json
{
  "depositProof": {
    "depositId": "string",
    "user": "0x...",
    "amountIdr": "string",
    "timestamp": "string",
    "bankReceiptHash": "0x...",
    "merkleRoot": "0x...",
    "merkleIndex": "number",
    "merkleProof": ["0x..."],
    "oracleSignature": "0x..."
  },
  "issuanceProof": {
    "issuanceId": "string",
    "depositProof": { ... },
    "recipient": "0x...",
    "amountIdr": "string",
    "nonce": "string",
    "prevJournalHash": "0x...",
    "minterSignature": "0x..."
  }
}
```

---

## 5. State Machines

### 5.1 Issuance State Machine

```
┌─────────┐     DEPOSIT_RECEIVED      ┌─────────────┐
│  NONE   │ ────────────────────────▶ │  DEPOSITED  │
└─────────┘                           └──────┬──────┘
                                              │ DEPOSIT_VERIFIED
                                              │ (oracle attestation +
                                              │  merkle proof +
                                              │  bank receipt hash)
                                              ▼
┌─────────┐     ISSUANCE_AUTHORIZED   ┌─────────────┐
│  MINTED │ ◀──────────────────────── │ AUTHORIZED  │
└─────────┘                           └─────────────┘
       │                                    │
       │ MINT_EXECUTED                      │ ISSUANCE_REJECTED
       │ (token.mint +                     │ (insufficient reserve,
       │  journal entry +                  │  KYC failure, staleness)
       │  issuance proof)                  │
       ▼                                    ▼
┌─────────┐                           ┌─────────┐
│ COMPLETED│                          │  FAILED │
└─────────┘                           └─────────┘
```

| State | Inputs | Preconditions | Authorization | State Transition | Cryptographic Verification | Failure Cases | Postconditions | Audit Events |
|-------|--------|---------------|---------------|------------------|----------------------------|---------------|----------------|--------------|
| **NONE** → **DEPOSITED** | `depositId`, `user`, `amountIdr`, `bankReceiptHash`, `merkleRoot`, `merkleIndex`, `merkleProof` | User KYC verified; amount > 0; depositId unique | Off-chain (bank webhook) | Store deposit record; emit `DepositReceived` | Verify merkle proof against root | Duplicate depositId; invalid merkle proof | Deposit recorded, pending verification | `DepositReceived(depositId, user, amountIdr, merkleRoot)` |
| **DEPOSITED** → **AUTHORIZED** | `oracleAggregateSig`, `oracleSetVersion`, `validUntil` | Oracle threshold met; attestation not stale (`block.timestamp ≤ validUntil`); fiat reserve ≥ totalSupply + amount | Oracle set (t-of-n) | Verify aggregate signature; check staleness; emit `DepositVerified` | `ecrecover(attestationHash) ∈ oracleSet`; `validUntil ≥ block.timestamp` | Stale attestation; insufficient oracle sigs; reserve < supply + amount | Deposit authorized for mint | `DepositVerified(depositId, oracleSetVersion)` |
| **AUTHORIZED** → **MINTED** | `recipient`, `nonce`, `minterSignature` | Nonce = expected next nonce; minter has `MINTER_ROLE`; recipient not blacklisted | Issuer (MINTER_ROLE) | `token.mint(recipient, amount)`; create journal entry; emit `Issued` | Verify `minterSignature` over `keccak256(issuanceId || recipient || amount || nonce)` | Nonce mismatch; minter unauthorized; blacklisted recipient; mint revert | Tokens minted; journal posted; supply updated | `Issued(issuanceId, recipient, amountIdr, nonce, journalEntryHash)` |
| **AUTHORIZED** → **FAILED** | `reason` | Any precondition failure | Issuer or auto-timeout | Mark deposit `REJECTED`; emit `IssuanceRejected` | N/A | KYC fail; reserve insufficient; attestation expired | Deposit rejected; funds returnable | `IssuanceRejected(depositId, reason)` |

### 5.2 Redemption State Machine

```
┌─────────┐      REDEMPTION_REQUEST     ┌──────────────┐
│  NONE   │ ──────────────────────────▶ │  REQUESTED   │
└─────────┘                             └──────┬───────┘
                                                │ BURN_EXECUTED
                                                │ (user calls token.burn)
                                                ▼
┌─────────┐      PAYOUT_AUTHORIZED     ┌──────────────┐
│ COMPLETED │ ◀─────────────────────── │  BURNED      │
└─────────┘                             └──────┬───────┘
       │                                        │ PAYOUT_REJECTED
       │ PAYOUT_EXECUTED                        │ (insufficient reserve,
       │ (bank transfer +                       │  KYC fail, sanction)
       │  journal entry +                       │
       │  redemption proof)                     │
       ▼                                        ▼
┌─────────┐                              ┌─────────┐
│ SETTLED │                              │  FAILED │
└─────────┘                              └─────────┘
```

| State | Inputs | Preconditions | Authorization | State Transition | Cryptographic Verification | Failure Cases | Postconditions | Audit Events |
|-------|--------|---------------|---------------|------------------|----------------------------|---------------|----------------|--------------|
| **NONE** → **REQUESTED** | `redemptionId`, `user`, `amountIdr`, `payoutDetailsHash` | User KYC verified; user balance ≥ amount; amount > 0; redemptionId unique | User (via API) | Store redemption request; emit `RedemptionRequested` | N/A | Insufficient balance; KYC fail; duplicate ID | Request recorded | `RedemptionRequested(redemptionId, user, amountIdr)` |
| **REQUESTED** → **BURNED** | `burnTxHash` | `token.burn(user, amount)` succeeded on-chain; event `Burned` emitted | User (on-chain) | Record burn; emit `TokensBurned` | Verify `Burned` event matches request | Burn revert; amount mismatch | Tokens burned; liability reduced | `TokensBurned(redemptionId, burnTxHash, amountIdr)` |
| **BURNED** → **PAYOUT_AUTHORIZED** | `burnerSignature`, `payoutReference` | Issuer has `BURNER_ROLE`; reserve ≥ amount; payout details valid | Issuer (BURNER_ROLE) | Authorize payout; emit `RedemptionAuthorized` | Verify `burnerSignature` over `keccak256(redemptionId || burnTxHash || payoutReference)` | Insufficient reserve; unauthorized burner; sanctions hit | Payout authorized | `RedemptionAuthorized(redemptionId, payoutReference)` |
| **PAYOUT_AUTHORIZED** → **SETTLED** | `bankTxReference`, `settlementTimestamp` | Bank transfer executed; journal entry created | Off-chain (treasury ops) | Record settlement; emit `RedemptionSettled` | N/A | Bank transfer fail; reconciliation mismatch | Funds paid; journal posted; liability cleared | `RedemptionSettled(redemptionId, bankTxReference, journalEntryHash)` |
| **BURNED** → **FAILED** | `reason` | Any precondition failure | Issuer or auto-timeout | Mark `REJECTED`; emit `RedemptionRejected` | N/A | Reserve insufficient; KYC/AML fail; sanctions | Burn reverted (if possible) or manual resolution | `RedemptionRejected(redemptionId, reason)` |

### 5.3 Reserve Attestation State Machine

```
┌─────────────┐     SUBMIT_ATTESTATION     ┌─────────────┐
│  STALE/     │ ─────────────────────────▶ │  PENDING    │
│  INITIAL    │                            └──────┬──────┘
└─────────────┘                                   │ VERIFY_THRESHOLD
                                                  │ (t-of-n sigs)
                                                  ▼
┌─────────────┐     ATTESTATION_VALID      ┌─────────────┐
│  ACTIVE     │ ◀────────────────────────── │  VALIDATED  │
└─────────────┘                            └─────────────┘
       │                                        │
       │ NEW_ATTESTATION                        │ STALENESS_EXCEEDED
       │ (supersedes)                           │ (validUntil < now)
       ▼                                        ▼
┌─────────────┐                          ┌─────────────┐
│  ACTIVE     │                          │   STALE     │
│  (new)      │                          │ (circuit    │
└─────────────┘                          │  breaker)   │
                                         └─────────────┘
```

| State | Inputs | Preconditions | Authorization | State Transition | Cryptographic Verification | Failure Cases | Postconditions | Audit Events |
|-------|--------|---------------|---------------|------------------|----------------------------|---------------|----------------|--------------|
| **STALE/INITIAL** → **PENDING** | `fiatBalanceIdr`, `timestamp`, `merkleRoot`, `oracleSignatures[]`, `oracleSetVersion` | Oracle set version matches current; signatures count ≥ threshold; `timestamp ≤ block.timestamp` | Oracle set members | Store pending; emit `AttestationSubmitted` | N/A | Wrong oracle set version; insufficient sigs; future timestamp | Pending verification | `AttestationSubmitted(attestationId, oracleSetVersion, sigCount)` |
| **PENDING** → **VALIDATED** | — | Aggregate signature verifies against current oracle set; `fiatBalanceIdr ≥ totalSupply` | Automatic (contract) | Compute aggregate; verify; emit `FiatBalanceUpdated` | `ecrecover(attestationHash)` matches ≥ t distinct oracle pubkeys; `fiatBalanceIdr ≥ totalSupply()` | Signature verification fail; reserve < supply | Attestation active; circuit breaker reset | `FiatBalanceUpdated(newBalanceIdr, attestationId, oracleSetVersion)` |
| **VALIDATED** → **ACTIVE** | — | Validation succeeded | Automatic | Set as current attestation; update `validUntil = timestamp + maxStaleness` | N/A | N/A | New active attestation | N/A (same as Validated) |
| **ACTIVE** → **STALE** | — | `block.timestamp > validUntil` | Automatic (view function) | `isStale()` returns true; circuit breaker triggers | N/A | N/A | Mint/burn paused; redemption blocked | `CircuitBreakerTriggered(reason: STALE_ATTESTATION)` |

### 5.4 Cross-Chain Transfer State Machine

```
SOURCE CHAIN                          DESTINATION CHAIN
┌─────────┐                           ┌─────────┐
│  NONE   │ ──lock()────────────────▶ │  NONE   │
└────┬────┘   (BridgeVault)          └────┬────┘
     │ TokensLocked                       │
     │ (event + nonce)                    │
     │                                    │
     │     ┌──────────────┐               │
     └────▶│   RELAYER    │──────────────▶│
           │  (off-chain) │   relay()     │
           └──────┬───────┘  (BridgeRelayer)│
                  │                        │
                  │     MessageRelayed     │
                  │     (event)            │
                  ▼                        ▼
           ┌─────────┐               ┌─────────┐
           │  LOCKED │               │  MINTED │
           └─────────┘               └─────────┘
```

| Phase | Contract | Inputs | Preconditions | Authorization | Verification | Failure Cases | Events |
|-------|----------|--------|---------------|---------------|--------------|---------------|--------|
| **Lock** | `BridgeVault.lock(token, recipient, amount, dstChainId)` | `token` allowlisted; `amount > 0`; `recipient != address(0)`; `dstChainId` registered; `allowance(token, msg.sender, vault) ≥ amount`; `vault.balance(token) + amount ≤ chainExposureLimit[dstChainId]` | User (token holder) | `transferFrom(msg.sender, vault, amount)` succeeds; `bridgeNonce++` | Insufficient allowance; token not allowlisted; chain not registered; exposure limit exceeded | `TokensLocked(bridgeNonce, sender, recipient, amount, dstChainId)` |
| **Relay** | `BridgeRelayer.relay(srcChainId, dstChainId, sourceBridge, destBridge, token, sender, recipient, amount, messageId)` | `messageId` not executed; `srcChainId` registered; `sourceBridge` matches config; `token` allowlisted; `verifier.verify(message)` = true; finality confirmed on src chain | Relayer (`RELAYER_ROLE`) | `verifier.verify()` checks: messageHash, oracle sigs, finality, allowlist, replay | Invalid message hash; finality not met; replay; token not allowlisted; verifier reject | `MessageRelayed(recipient, amount, messageId, srcChainId, dstChainId)` |
| **Mint** | `BridgeRelayer` calls `destBridge.release(token, bridgeNonce, recipient)` | `bridgeNonce` not processed; `token` matches; `recipient` matches | BridgeRelayer (via verifier) | `token.mint(recipient, amount)`; mark nonce processed | Nonce already processed; mint revert | `TokensReleased(bridgeNonce, recipient, amount)` |

---

## 6. Authorization Requirements

### 6.1 Role Matrix

| Operation | Required Role(s) | Additional Constraints |
|-----------|------------------|------------------------|
| `token.mint` | `MINTER_ROLE` | Only via `IssuanceController`; requires valid `IssuanceProof` |
| `token.burn` | `BURNER_ROLE` | Only via `RedemptionController`; requires valid `RedemptionProof` |
| `token.pause/unpause` | `PAUSER_ROLE` | Emergency only; timelocked in multisig |
| `token.blacklist/unblacklist` | `BLACKLISTER_ROLE` | AML/sanctions only; audit logged |
| `oracle.updateAttestation` | `ORACLE_ROLE` (threshold) | Aggregate sig verification on-chain |
| `bridge.lock` | None (user) | Allowance-based; token allowlisted; exposure limits |
| `bridge.relay` | `RELAYER_ROLE` | Verifier contract must approve |
| `multisig.execute` | `m` of `n` owners | 48h timelock for critical ops |
| `proxy.upgradeTo` | `UPGRADER_ROLE` (multisig) | 48h timelock; `proxiableUUID` check |
| `ledger.postEntry` | `DEFAULT_ADMIN_ROLE` | Double-entry balanced; hash-chain valid |
| `reconciliation.resolve` | `AUDITOR_ROLE` or `DEFAULT_ADMIN_ROLE` | Evidence required |

### 6.2 Access Control Invariants

1. **No single key controls mint/burn** — Requires both role + valid proof
2. **Oracle threshold ≥ 50% + 1** — Configurable; default 3-of-5
3. **Multisig threshold ≥ 50% + 1** — Default 3-of-5; 48h timelock
4. **Upgrade requires multisig + timelock** — No emergency upgrade path
5. **Pause is global** — Affects mint, burn, transfer; not redemption payout (off-chain)

---

## 7. Cryptographic Commitments and Verification Rules

### 7.1 Journal Hash Chain

```
Entry_0: hash = keccak256("GENESIS" || entry_number || entry_date || lines_hash)
Entry_n: hash = keccak256(prev_hash || entry_number || entry_date || lines_hash)
```

**Verification Rule:** For any posted entry `E_n`, `E_n.prev_hash == E_{n-1}.hash`. Genesis entry has `prev_hash = 0x0...0`.

### 7.2 Snapshot Merkle Commitment

Each daily `FinancialSnapshot` commits to:
- All account balances (Merkle tree of `Account.code → balance`)
- Total supply, reserve, liability
- Previous snapshot hash

```
snapshot_hash = keccak256(
  snapshot_date ||
  snapshot_type ||
  total_fiat_reserve ||
  customer_liability_reserve ||
  ... ||
  prev_snapshot_hash
)
```

### 7.3 Bridge Message Canonical Hash

```
messageHash = keccak256(
  abi.encodePacked(
    srcChainId,
    dstChainId,
    bridgeNonce,
    sender,
    recipient,
    token,
    amount,
    timestamp
  )
)
```

**Verification:** Relayer submits `messageId = messageHash`. Verifier checks:
1. `messageId` not previously executed (replay protection)
2. Source chain finality: `block.number ≥ lockBlock + confirmationBlocks[srcChainId]`
3. Oracle signatures on `messageHash` from source chain oracle set
4. Token allowlisted on destination
4. Exposure limit not exceeded

### 7.4 Reserve Attestation Verification

```
attestationHash = keccak256(
  abi.encodePacked(
    fiatBalanceIdr,
    timestamp,
    merkleRoot,
    oracleSetVersion
  )
)
```

**Threshold Verification:** Given `oraclePubkeys[0..n-1]` and `signatures[0..t-1]` (t ≥ threshold):
1. Recover `signer = ecrecover(attestationHash, sig)` for each sig
2. Count unique signers ∈ `oraclePubkeys`
3. Require `uniqueCount ≥ threshold`

---

## 8. Failure and Recovery Behavior

### 8.1 Failure Classification

| Class | Examples | Recovery Strategy |
|-------|----------|-------------------|
| **Transient** | RPC timeout, indexer lag, network partition | Retry with exponential backoff; idempotency keys |
| **Reorg** | Chain reorg ≤ `maxReorgDepth` (50 blocks) | Indexer detects; rolls back events; re-indexes from safe block |
| **Staleness** | Oracle attestation expired (`block.timestamp > validUntil`) | Circuit breaker pauses mint/burn; new attestation resumes |
| **Invariant Violation** | Reserve < supply; journal unbalanced; double-spend | Pause; manual investigation; governance resolution |
| **Critical** | Contract upgrade failure; multisig deadlock; key compromise | Emergency pause; multisig recovery; upgrade via timelock |

### 8.2 Circuit Breaker (On-Chain)

```solidity
// In ProofOfReserve
function isCircuitBreakerActive() external view returns (bool) {
    return block.timestamp > currentAttestation.validUntil
        || currentAttestation.fiatBalanceIdr < token.totalSupply();
}

// In IDRCToken (mint/burn)
function mint(...) external onlyMinter {
    require(!proofOfReserve.isCircuitBreakerActive(), "CIRCUIT_BREAKER_ACTIVE");
    ...
}
```

**Effect:** When active, `mint`, `burn`, `bridge.lock` revert. `transfer` unaffected. Redemption payout (off-chain) continues if reserve verified off-chain.

### 8.3 Reorg Recovery (Indexer)

1. **Detection:** Poll latest block; compare block hash at `cursor.lastIndexedBlock` with chain
2. **Rollback:** If mismatch, find common ancestor; set `cursor.lastIndexedBlock = ancestor - maxReorgDepth`
3. **Delete:** Remove all events with `block_number > safeBlock` for affected chain/contract
4. **Re-index:** Resume from `safeBlock + 1`
5. **Metrics:** Increment `reorgs_detected`, `reorgs_recovered`

### 8.4 Idempotency

| Operation | Idempotency Key | Mechanism |
|-----------|-----------------|-----------|
| Deposit webhook | `depositId` | Unique constraint; upsert on conflict |
| Mint authorization | `issuanceId` + `nonce` | Nonce strictly increasing; replay rejected |
| Burn request | `redemptionId` | Unique constraint; status machine prevents double-burn |
| Bridge lock | `bridgeNonce` | Monotonic per source chain; replay rejected on dest |
| Relay | `messageId` (hash) | `isMessageExecuted(messageId)` check |
| Journal post | `entry_number` | Unique, sequential; hash-chain prevents reordering |

---

## 9. Upgrade Requirements

### 9.1 UUPS Proxy Constraints

| Constraint | Enforcement |
|------------|-------------|
| **Only upgrader role** | `onlyUpgrader` modifier on `upgradeToAndCall` |
| **Timelock** | 48h delay via `TimelockController`; multisig proposes, executes after delay |
| **ProxiableUUID** | Implementation must return `PROXIABLE_UUID = keccak256("PROXIABLE")` |
| **Storage layout** | New implementation must append only; no reordering/deletion |
| **Initialization** | `initialize()` called once; `initializer` modifier prevents reinit |
| **Migration** | Optional `migrate(bytes calldata)` for state transitions |

### 9.2 Upgrade Procedure

1. **Propose:** Multisig calls `timelock.schedule(upgradeCalldata, 48h)`
2. **Review:** 48h window for audit/community review
3. **Execute:** Multisig calls `timelock.execute(upgradeCalldata)`
4. **Verify:** Post-upgrade health checks (supply, roles, balances)
5. **Rollback:** If critical issue, multisig schedules downgrade to previous impl

### 9.3 Forbidden Upgrades

- Changing token decimals, name, symbol
- Removing `MINTER_ROLE`/`BURNER_ROLE` gating
- Reducing oracle threshold below 50%+1
- Removing circuit breaker
- Changing bridge message hash format
- Removing hash-chain on journal entries

---

## 10. Interoperability Requirements

### 10.1 Supported Chains (Phase 1)

| Chain | Chain ID | Finality Blocks | Bridge Type | Status |
|-------|----------|-----------------|-------------|--------|
| Ethereum Mainnet | 1 | 12 | Canonical (BridgeVault + Relayer) | Planned |
| Polygon | 137 | 256 | Canonical | Planned |
| BSC | 56 | 15 | Canonical | Planned |
| Base | 8453 | 12 (L2) | Canonical | Planned |
| Arbitrum | 42161 | 12 (L2) | Canonical | Planned |

### 10.2 Token Allowlist

- Only allowlisted tokens can be bridged
- Allowlist managed by `RELAYER_ADMIN_ROLE` (multisig)
- Each chain has independent allowlist
- Native IDRT on each chain has fixed address (deployed via `DeployIDRC.s.sol`)

### 10.3 Exposure Limits

Per destination chain, configurable:
```
chainExposureLimit[dstChainId] = max tokens locked for that destination
```
Prevents unlimited liability if destination chain fails.

### 10.4 Cross-Chain Reconciliation

Daily job compares:
- Sum of `TokensLocked` events on source chains (unreleased)
- Sum of `TokensReleased` events on destination chains
- BridgeVault balances per token per chain
- **Invariant:** `totalLocked == totalReleased + vaultBalances`

---

## 11. Privacy Boundaries

### 11.1 Data Classification

| Data Type | On-Chain | Off-Chain (API/DB) | Retention |
|-----------|----------|-------------------|-----------|
| User address | Yes (pseudonymous) | Yes (KYC-linked) | 7 years post-relationship |
| Deposit amount | Yes (in events) | Yes (full detail) | 7 years |
| Bank receipt | Hash only | Encrypted (AES-256-GCM) | 7 years |
| KYC documents | No | Encrypted; selective disclosure | Per regulation |
| Payout details | Hash only | Encrypted | 7 years |
| Journal entries | Hash only | Full (audit) | Permanent |

### 11.2 Selective Disclosure (Future: ZK)

- **Credential:** `KYCVerified(address, level, expiry)` signed by issuer
- **Proof:** ZK-SNARK proving `level ≥ required` without revealing identity
- **Verifier:** On-chain `ZKVerifier` contract (Groth16/Plonk)
- **Current:** Off-chain KYC check + audit log; ZK deferred to Phase 2+

### 11.3 GDPR Compliance

- **Right to erasure:** Soft-delete (mark inactive); retain hash for audit integrity
- **Data portability:** API export of user's financial data (encrypted)
- **DPIA:** Documented in `LEGAL_AND_COMPLIANCE.md`

---

## 12. Governance Requirements

### 12.1 Multisig Governance

| Parameter | Value | Change Process |
|-----------|-------|----------------|
| Owners | 5 addresses | Multisig exec (3-of-5) |
| Threshold | 3 | Multisig exec (3-of-5) |
| Timelock | 48 hours | TimelockController (immutable delay) |
| Emergency pause | `PAUSER_ROLE` (1-of-1 multisig) | Immediate; auto-expires 24h |

### 12.2 Parameter Governance

| Parameter | Governance | Constraints |
|-----------|------------|-------------|
| Oracle set | Multisig + timelock | Threshold ≥ 50%+1; no single entity majority |
| Supply cap | Multisig + timelock | ≥ current supply; max 10T IDR |
| Bridge exposure limits | Multisig + timelock | Per chain; ≥ current exposure |
| Fee bps | Multisig + timelock | 0-100 bps; affects mint/burn only |
| Circuit breaker staleness | Multisig + timelock | 1h - 72h |

### 12.3 Audit and Transparency

- **Daily:** Automated reconciliation + snapshot (hash-chained)
- **Weekly:** Reserve attestation published (IPFS + on-chain)
- **Monthly:** Financial snapshot + collateralization report
- **Quarterly:** Independent auditor review (target)
- **Real-time:** `/api/v1/health`, `/api/v1/ledger/health` endpoints

---

## 13. Formal Invariants (For Testing/Verification)

### 13.1 On-Chain Invariants (Solidity `assert` / Foundry invariant tests)

```solidity
// IDRCToken
invariant totalSupply() <= SUPPLY_CAP;
invariant balanceOf(address(0)) == 0;
invariant !paused() || (totalSupply() == totalSupplyAtPause); // No mint/burn when paused

// ProofOfReserve
invariant getFiatBalanceIdr() >= IDRCToken.totalSupply() || isCircuitBreakerActive();
invariant oracleThreshold >= (oracleCount / 2) + 1;

// BridgeVault
invariant totalLocked(token) == sum(lockAmounts[dstChainId]);
invariant exposure[dstChainId] <= chainExposureLimit[dstChainId];

// BridgeRelayer
invariant isMessageExecuted(messageId) => message was verified by verifier;
invariant !isMessageExecuted(messageId) || nonceProcessed[srcChainId][nonce];
```

### 13.2 Off-Chain Invariants (Ledger Service)

```python
# Double-entry
assert sum(journal_line.debit for line in entry.lines) == sum(journal_line.credit for line in entry.lines)

# Hash chain
assert entry.prev_hash == previous_entry.hash if previous_entry else ZERO_HASH

# Reserve ≥ Liability (daily)
assert get_bank_reserve() + get_pending_deposits() >= get_token_liability() + get_pending_withdrawals()

# Snapshot hash chain
assert snapshot.prev_snapshot_hash == previous_snapshot.snapshot_hash

# Reconciliation
assert abs(reconciliation.difference) <= TOLERANCE (1 IDR = 1e18 wei)
```

---

## 14. Version History

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 0.1.0-draft | 2026-12-18 | System | Initial draft from MASTER PROMPT Phase 1 |

---

## 15. References

- [INITIAL_AUDIT.md](../LAUNCH/INITIAL_AUDIT.md) — Baseline security assessment
- [SECURITY_AUDIT.md](../LAUNCH/SECURITY_AUDIT.md) — Internal security review
- [LEGAL_AND_COMPLIANCE.md](../LAUNCH/LEGAL_AND_COMPLIANCE.md) — Regulatory analysis
- [DEPLOYMENT.md](../LAUNCH/DEPLOYMENT.md) — Infrastructure deployment
- [IDRCToken.sol](../../contracts/token/IDRCToken.sol) — Token implementation
- [ProofOfReserve.sol](../../contracts/reserve/ProofOfReserve.sol) — Reserve attestation
- [BridgeVault.sol](../../contracts/bridge/BridgeVault.sol) — Cross-chain lock
- [BridgeRelayer.sol](../../contracts/bridge/BridgeRelayer.sol) — Cross-chain relay
- [MultisigWallet.sol](../../contracts/multisig/MultisigWallet.sol) — Governance
- [ledger_service.py](../../services/api/services/ledger_service.py) — Financial truth engine
- [indexer.py](../../services/indexer/indexer.py) — Event indexing with reorg handling