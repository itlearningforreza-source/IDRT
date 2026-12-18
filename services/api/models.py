"""
IDRC API Models
Pydantic models for request/response validation
"""
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from eth_utils import to_checksum_address


# ============================================================
# Enums
# ============================================================

class Role(str, Enum):
    DEFAULT_ADMIN = "DEFAULT_ADMIN_ROLE"
    MINTER = "MINTER_ROLE"
    BURNER = "BURNER_ROLE"
    PAUSER = "PAUSER_ROLE"
    UPGRADER = "UPGRADER_ROLE"
    BLACKLISTER = "BLACKLISTER_ROLE"
    ORACLE = "ORACLE_ROLE"
    AUDITOR = "AUDITOR_ROLE"
    RELAYER = "RELAYER_ROLE"
    RELAYER_ADMIN = "RELAYER_ADMIN_ROLE"


class TransactionStatus(str, Enum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    EXECUTED = "EXECUTED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class AlertLevel(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class ChainId(int, Enum):
    ETHEREUM = 1
    POLYGON = 137
    BSC = 56
    ARBITRUM = 42161
    OPTIMISM = 10
    BASE = 8453
    SEPOLIA = 11155111
    AMOY = 80002


# ============================================================
# Base Models
# ============================================================

class AddressStr(str):
    """Ethereum address with checksum validation"""

    @classmethod
    def __get_pydantic_core_schema__(cls, _source_type, _handler):
        from pydantic_core import core_schema
        return core_schema.no_info_after_validator_function(
            cls._validate,
            core_schema.str_schema(),
            serialization=core_schema.to_string_ser_schema(),
        )

    @classmethod
    def _validate(cls, v):
        if isinstance(v, str):
            try:
                return to_checksum_address(v)
            except Exception:
                raise ValueError("Invalid Ethereum address")
        raise ValueError("Address must be a string")


class WeiAmount(int):
    """Token amount in wei (18 decimals)"""

    @classmethod
    def __get_pydantic_core_schema__(cls, _source_type, _handler):
        from pydantic_core import core_schema
        return core_schema.no_info_after_validator_function(
            cls._validate,
            core_schema.union_schema([
                core_schema.int_schema(),
                core_schema.str_schema(),
            ]),
            serialization=core_schema.to_string_ser_schema(),
        )

    @classmethod
    def _validate(cls, v):
        if isinstance(v, (int, str)):
            return int(v)
        if isinstance(v, (float, Decimal)):
            return int(Decimal(str(v)) * 10**18)
        raise ValueError("Amount must be a number")


class IDRCAmount(Decimal):
    """Token amount in IDRC (human readable, 18 decimals)"""

    @classmethod
    def __get_pydantic_core_schema__(cls, _source_type, _handler):
        from pydantic_core import core_schema
        return core_schema.no_info_after_validator_function(
            cls._validate,
            core_schema.union_schema([
                core_schema.int_schema(),
                core_schema.float_schema(),
                core_schema.str_schema(),
                core_schema.decimal_schema(),
            ]),
            serialization=core_schema.to_string_ser_schema(),
        )

    @classmethod
    def _validate(cls, v):
        if isinstance(v, (int, float, str, Decimal)):
            return Decimal(str(v))
        raise ValueError("Amount must be a number")

    def to_wei(self) -> int:
        return int(self * 10**18)


# ============================================================
# Request Models
# ============================================================

class TokenMintRequest(BaseModel):
    to: AddressStr = Field(..., description="Recipient address")
    amount: IDRCAmount = Field(..., gt=0, description="Amount in IDRC")


class TokenBurnRequest(BaseModel):
    from_address: AddressStr = Field(..., alias="from", description="Address to burn from")
    amount: IDRCAmount = Field(..., gt=0, description="Amount in IDRC")


class TokenTransferRequest(BaseModel):
    from_address: AddressStr = Field(..., alias="from", description="Sender address")
    to: AddressStr = Field(..., description="Recipient address")
    amount: IDRCAmount = Field(..., gt=0, description="Amount in IDRC")


class TokenApproveRequest(BaseModel):
    spender: AddressStr = Field(..., description="Spender address")
    amount: IDRCAmount = Field(..., ge=0, description="Amount in IDRC")


class TokenPermitRequest(BaseModel):
    owner: AddressStr
    spender: AddressStr
    value: IDRCAmount
    deadline: int = Field(..., description="Unix timestamp deadline")
    v: int = Field(..., ge=0, le=255)
    r: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")
    s: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")


class MultisigProposeRequest(BaseModel):
    to: AddressStr
    value: str = Field(default="0", description="ETH value in wei")
    data: str = Field(default="0x", description="Calldata")
    description: Optional[str] = None
    # caller derived from authenticated user


class MultisigConfirmRequest(BaseModel):
    transaction_id: int = Field(..., ge=0)
    # caller derived from authenticated user


class MultisigExecuteRequest(BaseModel):
    transaction_id: int = Field(..., ge=0)
    # caller derived from authenticated user


class RoleGrantRequest(BaseModel):
    role: Role
    account: AddressStr


class RoleRevokeRequest(BaseModel):
    role: Role
    account: AddressStr


class PauseRequest(BaseModel):
    """Pause request - caller derived from authenticated user"""
    pass


class BlacklistRequest(BaseModel):
    account: AddressStr
    # caller derived from authenticated user


class ReserveProofRequest(BaseModel):
    proof_hash: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$", description="Keccak-256 hash of audit report; must equal keccak256(reportData) for on-chain verifyProof")
    reported_fiat_idr: IDRCAmount = Field(..., gt=0, description="Reported fiat balance in IDR")
    # caller derived from authenticated user


class ReserveOracleUpdateRequest(BaseModel):
    new_balance_idr: IDRCAmount = Field(..., ge=0, description="New fiat balance in IDR")
    # caller derived from authenticated user


class BridgeTransferRequest(BaseModel):
    src_chain: ChainId
    dst_chain: ChainId
    sender: AddressStr
    recipient: AddressStr
    amount: IDRCAmount = Field(..., gt=0)


class BridgeCompleteRequest(BaseModel):
    bridge_nonce: int = Field(..., ge=0)
    src_chain: ChainId
    dst_chain: ChainId
    recipient: AddressStr
    amount: IDRCAmount = Field(..., gt=0)


class UpgradeRequest(BaseModel):
    new_implementation: AddressStr
    # caller derived from authenticated user
    init_data: Optional[str] = None


# ============================================================
# Response Models
# ============================================================

class BaseResponse(BaseModel):
    success: bool = True
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc).replace(tzinfo=None))


class TokenInfoResponse(BaseResponse):
    name: str
    symbol: str
    decimals: int
    total_supply: IDRCAmount
    supply_cap: IDRCAmount
    paused: bool
    reserve_proof_hash: str


class BalanceResponse(BaseResponse):
    address: AddressStr
    balance: IDRCAmount
    balance_wei: WeiAmount


class AllowanceResponse(BaseResponse):
    owner: AddressStr
    spender: AddressStr
    allowance: IDRCAmount
    allowance_wei: WeiAmount


class TransactionResponse(BaseResponse):
    tx_hash: str
    status: TransactionStatus
    block_number: Optional[int] = None
    gas_used: Optional[int] = None


class MultisigTransactionResponse(BaseResponse):
    transaction_id: int
    to: AddressStr
    value: WeiAmount
    data: str
    executed: bool
    confirmations: int
    threshold: int
    confirmers: List[AddressStr]
    proposed_by: AddressStr
    submission_time: datetime


class MultisigListResponse(BaseResponse):
    pending: List[MultisigTransactionResponse]
    confirmed: List[MultisigTransactionResponse]
    executed: List[MultisigTransactionResponse]


class RoleResponse(BaseResponse):
    role: Role
    members: List[AddressStr]


class ReserveStatusResponse(BaseResponse):
    fiat_balance_idr: IDRCAmount
    latest_proof_hash: str
    last_oracle_update: Optional[datetime]
    reserve_ratio: Decimal
    is_fully_collateralised: bool
    audit_report_count: int


class AuditReportResponse(BaseResponse):
    seq: int
    proof_hash: str
    reported_fiat_idr: IDRCAmount
    submitted_by: AddressStr
    timestamp: datetime


class BridgeStatusResponse(BaseResponse):
    chain_id: ChainId
    total_locked: IDRCAmount
    relayer: AddressStr
    vault_address: AddressStr
    token_address: AddressStr


class BridgeTransferResponse(BaseResponse):
    bridge_nonce: int
    src_chain: ChainId
    dst_chain: ChainId
    sender: AddressStr
    recipient: AddressStr
    amount: IDRCAmount
    lock_tx_hash: str


class AlertResponse(BaseResponse):
    level: AlertLevel
    code: str
    message: str
    timestamp: datetime


class DashboardResponse(BaseResponse):
    token: TokenInfoResponse
    reserve: ReserveStatusResponse
    multisig: Dict[str, Any]
    alerts: List[AlertResponse]
    top_holders: List[Dict[str, Any]]
    recent_events: List[str]


class PaginatedResponse(BaseModel):
    items: List[Any]
    total: int
    page: int
    page_size: int
    total_pages: int


# ============================================================
# WebSocket Models
# ============================================================

class WSMessage(BaseModel):
    type: str
    payload: Dict[str, Any]
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc).replace(tzinfo=None))


class WSSubscription(BaseModel):
    channels: List[str]  # e.g., ["token.transfers", "multisig.tx", "reserve.updates", "bridge.events"]

# ============================================================
# Financial Ledger Models
# ============================================================

class AccountType(str, Enum):
    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    EQUITY = "EQUITY"
    REVENUE = "REVENUE"
    EXPENSE = "EXPENSE"

class EntryStatus(str, Enum):
    DRAFT = "DRAFT"
    POSTED = "POSTED"
    REVERSED = "REVERSED"

class ReconciliationStatus(str, Enum):
    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    RESOLVED = "RESOLVED"
    FALSE_POSITIVE = "FALSE_POSITIVE"

class AccountBase(BaseModel):
    code: str = Field(..., max_length=20, description="Account code (e.g., 1010)")
    name: str = Field(..., max_length=100)
    type: AccountType
    currency: str = Field(default="IDR", max_length=3)
    parent_code: Optional[str] = Field(None, max_length=20)
    is_active: bool = True
    description: Optional[str] = None

class AccountCreate(AccountBase):
    pass

class AccountResponse(AccountBase):
    id: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class JournalLineBase(BaseModel):
    account_code: str = Field(..., max_length=20)
    debit: int = Field(default=0, ge=0, description="Debit amount in wei")
    credit: int = Field(default=0, ge=0, description="Credit amount in wei")
    description: Optional[str] = None

class JournalLineCreate(JournalLineBase):
    pass

class JournalLineResponse(JournalLineBase):
    id: str
    journal_entry_id: str
    line_number: int
    account_name: Optional[str] = None

    class Config:
        from_attributes = True

class JournalEntryBase(BaseModel):
    entry_date: date
    description: str
    reference_type: str = Field(..., max_length=50)
    reference_id: Optional[str] = Field(None, max_length=100)

class JournalEntryCreate(JournalEntryBase):
    lines: List[JournalLineCreate] = Field(..., min_length=2)

class JournalEntryPost(BaseModel):
    posted_by: Optional[str] = None

class JournalEntryReverse(BaseModel):
    reversed_by: Optional[str] = None
    reason: str = Field(..., min_length=1)

class JournalEntryResponse(JournalEntryBase):
    id: str
    entry_number: int
    status: EntryStatus
    created_by: Optional[str] = None
    created_at: datetime
    posted_at: Optional[datetime] = None
    posted_by: Optional[str] = None
    reversed_at: Optional[datetime] = None
    reversed_by: Optional[str] = None
    reversal_reason: Optional[str] = None
    prev_hash: Optional[str] = None
    lines: List[JournalLineResponse] = []

    class Config:
        from_attributes = True

class ReconciliationBase(BaseModel):
    reconciliation_date: date
    type: str = Field(..., max_length=50)
    expected_value: int = Field(..., ge=0)
    actual_value: int = Field(..., ge=0)
    difference: int
    status: ReconciliationStatus = ReconciliationStatus.OPEN
    notes: Optional[str] = None

class ReconciliationResponse(ReconciliationBase):
    id: str
    resolved_at: Optional[datetime] = None
    resolved_by: Optional[str] = None
    created_at: datetime

    class Config:
        from_attributes = True

class FinancialSnapshotBase(BaseModel):
    snapshot_date: date
    snapshot_type: str = Field(..., max_length=20)
    total_fiat_reserve: int = Field(default=0, ge=0)
    customer_liability_reserve: int = Field(default=0, ge=0)
    operational_cash: int = Field(default=0, ge=0)
    fee_revenue_reserve: int = Field(default=0, ge=0)
    pending_deposits: int = Field(default=0, ge=0)
    encumbered_reserve: int = Field(default=0, ge=0)
    total_token_liability: int = Field(default=0, ge=0)
    pending_withdrawals: int = Field(default=0, ge=0)
    onchain_total_supply: int = Field(default=0, ge=0)
    onchain_reserve_balance: int = Field(default=0, ge=0)
    collateralization_ratio_bps: Optional[int] = None

class FinancialSnapshotResponse(FinancialSnapshotBase):
    id: str
    prev_snapshot_hash: Optional[str] = None
    snapshot_hash: str
    created_at: datetime

    class Config:
        from_attributes = True

class DailyReconciliationRequest(BaseModel):
    reconciliation_date: date = Field(default_factory=date.today)

class FinancialHealthResponse(BaseModel):
    total_token_liability: IDRCAmount
    total_fiat_reserve: IDRCAmount
    collateralization_ratio_bps: Optional[int]
    is_fully_collateralized: bool
    supply_cap_utilization_bps: Optional[int]
    pending_deposits: IDRCAmount
    pending_withdrawals: IDRCAmount
    encumbered_reserve: IDRCAmount
    fee_revenue: IDRCAmount
    last_reconciliation_date: Optional[date]
    reconciliation_status: Dict[str, ReconciliationStatus]


# ============================================================
# Financial Truth Engine Models (Phase 2)
# ============================================================

class ReserveRegistryStateResponse(BaseModel):
    chain_id: int
    total_supply: WeiAmount
    fiat_balance_idr: WeiAmount
    last_oracle_update: Optional[datetime]
    collateralization_ratio_bps: int
    is_fully_collateralized: bool
    oracle_signers: List[AddressStr]
    required_signatures: int
    oracle_signer_count: int
    latest_attestation: Optional[Dict[str, Any]] = None
    latest_proof_hash: str
    audit_report_count: int
    staleness_threshold: int
    attestation_validity: int
    error: Optional[str] = None


class DepositVerificationRequest(BaseModel):
    deposit_id: str
    expected_amount: IDRCAmount = Field(..., gt=0)
    expected_beneficiary: AddressStr
    chain_id: ChainId = ChainId.ETHEREUM


class DepositVerificationResponse(BaseModel):
    verified: bool
    deposit_id: Optional[str] = None
    amount_wei: Optional[int] = None
    beneficiary: Optional[AddressStr] = None
    reserve_proof_hash: Optional[str] = None
    onchain_reserve: Optional[int] = None
    collateralization_bps: Optional[int] = None
    verified_at: Optional[int] = None
    reason: Optional[str] = None


class IssuanceAuthorizationRequest(BaseModel):
    deposit_id: str
    beneficiary: AddressStr
    amount: IDRCAmount = Field(..., gt=0)
    expiration_hours: int = Field(default=24, ge=1, le=168)
    chain_id: ChainId = ChainId.ETHEREUM


class IssuanceAuthorizationConsumeRequest(BaseModel):
    deposit_id: str
    beneficiary: AddressStr
    amount: IDRCAmount = Field(..., gt=0)
    tx_hash: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")
    chain_id: ChainId = ChainId.ETHEREUM


class DetailedFinancialHealthResponse(BaseModel):
    ledger: Dict[str, Any]
    onchain: Dict[str, Any]
    reserve_registry: Dict[str, Any]
    reconciliation: Dict[str, Any]
    alerts: List[Dict[str, Any]]


class ReconciliationType(str, Enum):
    DAILY_SUPPLY = "DAILY_SUPPLY"
    DAILY_RESERVE = "DAILY_RESERVE"
    COLLATERALIZATION = "COLLATERALIZATION"
    DEPOSIT_MINT_PARITY = "DEPOSIT_MINT_PARITY"
    REDEMPTION_BURNOUT_PARITY = "REDEMPTION_BURNOUT_PARITY"
    BRIDGE_LOCK_RELEASE_PARITY = "BRIDGE_LOCK_RELEASE_PARITY"
    ORACLE_FRESHNESS = "ORACLE_FRESHNESS"


class ReserveOracleUpdateRequest(BaseModel):
    fiat_balance_idr: IDRCAmount = Field(..., ge=0)
    submitted_by: AddressStr
    tx_hash: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")
    block_number: int = Field(..., ge=0)
    chain_id: ChainId = ChainId.ETHEREUM


class AuditProofSubmittedRequest(BaseModel):
    proof_hash: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")
    reported_fiat_idr: IDRCAmount = Field(..., gt=0)
    submitted_by: AddressStr
    tx_hash: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")
    chain_id: ChainId = ChainId.ETHEREUM


class ReserveCircuitBreakerRequest(BaseModel):
    staleness_threshold: int = Field(..., gt=0)
    last_update: int = Field(..., ge=0)
    triggered_by: AddressStr
    tx_hash: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")
    chain_id: ChainId = ChainId.ETHEREUM


# ============================================================
# Redemption Models (Phase 3 - Redemption Protocol)
# ============================================================

class RedemptionState(str, Enum):
    REQUESTED = "REQUESTED"
    COMPLIANCE_PENDING = "COMPLIANCE_PENDING"
    COMPLIANCE_APPROVED = "COMPLIANCE_APPROVED"
    COMPLIANCE_REJECTED = "COMPLIANCE_REJECTED"
    PAYOUT_INITIATED = "PAYOUT_INITIATED"
    PAYOUT_COMPLETED = "PAYOUT_COMPLETED"
    PAYOUT_FAILED = "PAYOUT_FAILED"
    REFUNDED = "REFUNDED"


class RedemptionRequest(BaseModel):
    amount: IDRCAmount = Field(..., gt=0, description="Amount to redeem in IDRC")
    beneficiary_bank: AddressStr = Field(..., description="Destination bank identifier")
    bank_account_ref: str = Field(..., min_length=1, description="Bank account reference")
    fee_bps: Optional[int] = Field(default=None, ge=0, le=1000, description="Fee in basis points (optional, uses default if not provided)")
    chain_id: ChainId = ChainId.ETHEREUM


class RedemptionReviewRequest(BaseModel):
    redemption_id: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")
    approved: bool
    reason: Optional[str] = Field(default=None, description="Required if rejected")


class RedemptionPayoutInitiateRequest(BaseModel):
    redemption_id: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")
    payout_reference: str = Field(..., min_length=1, description="Bank transfer reference")


class RedemptionPayoutCompleteRequest(BaseModel):
    redemption_id: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")


class RedemptionPayoutFailRequest(BaseModel):
    redemption_id: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")
    reason: str = Field(..., min_length=1)


class RedemptionRefundRequest(BaseModel):
    redemption_id: str = Field(..., pattern=r"^0x[0-9a-fA-F]{64}$")
    refund_amount: IDRCAmount = Field(..., gt=0, description="Amount to refund in IDRC")


class RedemptionResponse(BaseModel):
    redemption_id: str
    user: AddressStr
    amount: IDRCAmount
    net_amount: IDRCAmount
    fee_bps: int
    state: RedemptionState
    requested_at: int
    beneficiary_bank: AddressStr
    bank_account_ref: str
    compliance_reviewer: Optional[AddressStr] = None
    reviewed_at: Optional[int] = None
    rejection_reason: Optional[str] = None
    payout_operator: Optional[AddressStr] = None
    payout_initiated_at: Optional[int] = None
    payout_reference: Optional[str] = None
    payout_completed_at: Optional[int] = None
    failure_reason: Optional[str] = None
    refunded_at: Optional[int] = None
    refund_tx_hash: Optional[str] = None


class RedemptionListResponse(BaseModel):
    items: List[RedemptionResponse]
    total: int
    page: int
    page_size: int
    total_pages: int


class RedemptionConfigResponse(BaseModel):
    default_fee_bps: int
    max_fee_bps: int
    min_redemption_amount: IDRCAmount
    max_redemption_amount: IDRCAmount
    payout_timeout: int
