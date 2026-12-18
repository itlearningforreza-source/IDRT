// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import { IIDRCToken } from "../interfaces/IIDRCToken.sol";
import { IProofOfReserve } from "../interfaces/IReserve.sol";
import { AccessControl } from "@openzeppelin/contracts/access/AccessControl.sol";
import { ReentrancyGuard } from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import { Pausable } from "@openzeppelin/contracts/utils/Pausable.sol";
import { ECDSA } from "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import { Context } from "@openzeppelin/contracts/utils/Context.sol";

/**
 * @title IssuanceController
 * @notice Manages deposit-backed IDRC token issuance with state machine
 * @dev Implements PCFN Phase 3: Issuance Protocol
 *
 * Flow:
 * 1. User deposits fiat → Bank confirms → Off-chain system creates IssuanceAuthorization
 * 2. Authorization recorded on-chain with depositId, beneficiary, amount, expiry, reserveProofHash
 * 3. Minter calls mintFromAuthorization(depositId) → Validates auth → Mints tokens → Marks consumed
 * 4. All steps require valid reserve attestation (circuit breaker check)
 */
contract IssuanceController is AccessControl, ReentrancyGuard, Pausable {
    function _msgSender() internal view override(Context) returns (address) {
        return msg.sender;
    }

    // ============================================================
    // Role Constants
    // ============================================================
    bytes32 public constant MINTER_ROLE = keccak256("MINTER_ROLE");
    bytes32 public constant COMPLIANCE_ROLE = keccak256("COMPLIANCE_ROLE");
    bytes32 public constant DEPOSIT_VERIFIER_ROLE = keccak256("DEPOSIT_VERIFIER_ROLE");

    // ============================================================
    // State Machine: Issuance States
    // ============================================================
    enum IssuanceState {
        PENDING_DEPOSIT_VERIFICATION,  // Awaiting bank deposit confirmation
        AUTHORIZED,                    // Deposit verified, authorization created
        MINTED,                        // Tokens minted to beneficiary
        EXPIRED,                       // Authorization expired
        REVOKED                        // Authorization revoked (compliance)
    }

    // ============================================================
    // Data Structures
    // ============================================================
    struct IssuanceAuthorization {
        bytes32 depositId;              // Unique deposit identifier (hash of bank receipt)
        address beneficiary;            // Recipient of minted tokens
        uint256 amount;                 // Exact amount in wei (18 decimals)
        uint256 createdAt;              // Authorization timestamp
        uint256 expiresAt;              // Expiration timestamp
        bytes32 reserveProofHash;       // ProofOfReserve state at authorization
        address authorizedBy;           // Verifier who authorized
        IssuanceState state;            // Current state
        bool complianceApproved;        // Compliance check passed
        uint256 mintedAt;               // When minted (0 if not minted)
        bytes32 mintTxHash;             // Mint transaction hash
    }

    struct DepositRecord {
        bytes32 depositId;
        uint256 amountIdr;              // Fiat amount in IDR (not wei)
        string senderBank;              // Sending bank identifier
        string bankReference;           // Bank transaction reference
        uint256 receivedAt;             // When deposit received
        bool verified;                  // Verified by deposit verifier
        bytes32 proofHash;              // Hash of bank receipt/document
    }

    // ============================================================
    // State Variables
    // ============================================================
    IIDRCToken public immutable token;
    IProofOfReserve public immutable proofOfReserve;

    mapping(bytes32 => IssuanceAuthorization) public issuanceAuthorizations;
    mapping(bytes32 => DepositRecord) public depositRecords;
    mapping(bytes32 => bool) public consumedDepositIds;

    // Configuration
    uint256 public maxAuthorizationLifetime;  // Max time between auth and mint (default 24h)
    uint256 public minComplianceDelay;        // Min time for compliance review (default 1h)

    // Events
    event DepositRecorded(
        bytes32 indexed depositId,
        uint256 amountIdr,
        address indexed beneficiary,
        string bankReference
    );
    event DepositVerified(bytes32 indexed depositId, address indexed verifier);
    event IssuanceAuthorized(
        bytes32 indexed depositId,
        address indexed beneficiary,
        uint256 amount,
        uint256 expiresAt
    );
    event IssuanceMinted(
        bytes32 indexed depositId,
        address indexed beneficiary,
        uint256 amount,
        bytes32 reserveProofHash
    );
    event IssuanceRevoked(
        bytes32 indexed depositId,
        address indexed revoker,
        string reason
    );
    event IssuanceExpired(bytes32 indexed depositId);
    event ConfigUpdated(string parameter, uint256 oldValue, uint256 newValue);

    // Custom Errors
    error ZeroAddress();
    error InvalidDepositId();
    error DepositAlreadyRecorded(bytes32 depositId);
    error DepositNotFound(bytes32 depositId);
    error DepositNotVerified(bytes32 depositId);
    error AuthorizationNotFound(bytes32 depositId);
    error AuthorizationNotAuthorized(bytes32 depositId);
    error AuthorizationExpired(bytes32 depositId, uint256 expiresAt, uint256 now);
    error AuthorizationRevoked(bytes32 depositId);
    error AuthorizationAlreadyMinted(bytes32 depositId);
    error InvalidAmount(uint256 amount);
    error InvalidBeneficiary(address beneficiary);
    error InvalidReserveProof(bytes32 expected, bytes32 actual);
    error CircuitBreakerActive();
    error SupplyCapExceeded(uint256 requested, uint256 cap);
    error ComplianceNotApproved(bytes32 depositId);
    error InsufficientComplianceDelay(uint256 createdAt, uint256 minDelay, uint256 now);
    error InvalidStateTransition(IssuanceState from, IssuanceState to);
    error OnlyVerifierAllowed();
    error OnlyComplianceAllowed();

    // ============================================================
    // Constructor
    // ============================================================
    constructor(
        address token_,
        address proofOfReserve_,
        address admin,
        address minter,
        address compliance,
        address depositVerifier
    ) {
        token = IIDRCToken(token_);
        proofOfReserve = IProofOfReserve(proofOfReserve_);

        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(MINTER_ROLE, minter);
        _grantRole(COMPLIANCE_ROLE, compliance);
        _grantRole(DEPOSIT_VERIFIER_ROLE, depositVerifier);

        maxAuthorizationLifetime = 24 hours;
        minComplianceDelay = 1 hours;
    }

    // ============================================================
    // Deposit Recording (Off-chain system calls after bank confirmation)
    // ============================================================

    /**
     * @notice Record a fiat deposit received from bank
     * @dev Called by DEPOSIT_VERIFIER_ROLE after bank confirms deposit
     * @param depositId Unique identifier (hash of bank receipt)
     * @param amountIdr Fiat amount in IDR (not wei)
     * @param beneficiary Address to receive minted tokens
     * @param senderBank Bank identifier
     * @param bankReference Bank transaction reference
     * @param proofHash Hash of bank receipt document
     */
    function recordDeposit(
        bytes32 depositId,
        uint256 amountIdr,
        address beneficiary,
        string calldata senderBank,
        string calldata bankReference,
        bytes32 proofHash
    ) external onlyRole(DEPOSIT_VERIFIER_ROLE) nonReentrant whenNotPaused {
        if (depositId == bytes32(0)) revert InvalidDepositId();
        if (amountIdr == 0) revert InvalidAmount(amountIdr);
        if (beneficiary == address(0)) revert InvalidBeneficiary(beneficiary);
        if (depositRecords[depositId].depositId != bytes32(0)) revert DepositAlreadyRecorded(depositId);

        DepositRecord storage deposit = depositRecords[depositId];
        deposit.depositId = depositId;
        deposit.amountIdr = amountIdr;
        deposit.senderBank = senderBank;
        deposit.bankReference = bankReference;
        deposit.receivedAt = block.timestamp;
        deposit.verified = false;  // Requires separate verification step
        deposit.proofHash = proofHash;

        emit DepositRecorded(depositId, amountIdr, beneficiary, bankReference);
    }

    /**
     * @notice Verify a recorded deposit (compliance/AML check)
     * @dev Called by DEPOSIT_VERIFIER_ROLE after compliance review
     */
    function verifyDeposit(bytes32 depositId) external onlyRole(DEPOSIT_VERIFIER_ROLE) nonReentrant {
        DepositRecord storage deposit = depositRecords[depositId];
        if (deposit.depositId == bytes32(0)) revert DepositNotFound(depositId);
        if (deposit.verified) revert InvalidStateTransition(IssuanceState.PENDING_DEPOSIT_VERIFICATION, IssuanceState.AUTHORIZED);

        deposit.verified = true;
        emit DepositVerified(depositId, msg.sender);
    }

    // ============================================================
    // Issuance Authorization (Compliance + Reserve Check)
    // ============================================================

    /**
     * @notice Create issuance authorization after deposit verified
     * @dev Called by COMPLIANCE_ROLE after deposit verified and compliance approved
     * @param depositId Deposit identifier
     * @param beneficiary Token recipient
     * @param amount Amount to mint (wei)
     * @param expiresAt Expiration timestamp
     * @param complianceApproved Whether compliance check passed
     */
    function authorizeIssuance(
        bytes32 depositId,
        address beneficiary,
        uint256 amount,
        uint256 expiresAt,
        bool complianceApproved
    ) external onlyRole(COMPLIANCE_ROLE) nonReentrant whenNotPaused {
        // Validate deposit
        DepositRecord storage deposit = depositRecords[depositId];
        if (deposit.depositId == bytes32(0)) revert DepositNotFound(depositId);
        if (!deposit.verified) revert DepositNotVerified(depositId);
        if (deposit.amountIdr == 0) revert InvalidAmount(0);

        // Validate amount matches deposit (1 IDR = 1 IDRC = 1e18 wei)
        uint256 expectedAmount = deposit.amountIdr * 1e18;
        if (amount != expectedAmount) revert InvalidAmount(amount);

        // Validate beneficiary matches deposit record
        // Note: In practice, beneficiary would be stored in deposit record
        // For now, we allow any beneficiary but log it

        // Validate expiration
        if (expiresAt <= block.timestamp) revert AuthorizationExpired(depositId, expiresAt, block.timestamp);
        if (expiresAt > block.timestamp + maxAuthorizationLifetime) {
            revert InvalidStateTransition(IssuanceState.PENDING_DEPOSIT_VERIFICATION, IssuanceState.AUTHORIZED);
        }

        // Check compliance delay
        if (block.timestamp < deposit.receivedAt + minComplianceDelay) {
            revert InsufficientComplianceDelay(deposit.receivedAt, minComplianceDelay, block.timestamp);
        }

        // Check circuit breaker
        if (proofOfReserve.isStale(7200)) revert CircuitBreakerActive();

        // Get current reserve proof hash
        bytes32 currentProofHash = proofOfReserve.latestProofHash();

        // Check supply cap
        if (token.totalSupply() + amount > 10_000_000_000 * 1e18) {
            revert SupplyCapExceeded(token.totalSupply() + amount, 10_000_000_000 * 1e18);
        }

        // Create authorization
        IssuanceAuthorization storage auth = issuanceAuthorizations[depositId];
        if (auth.depositId != bytes32(0)) revert InvalidStateTransition(IssuanceState.PENDING_DEPOSIT_VERIFICATION, IssuanceState.AUTHORIZED);

        auth.depositId = depositId;
        auth.beneficiary = beneficiary;
        auth.amount = amount;
        auth.createdAt = block.timestamp;
        auth.expiresAt = expiresAt;
        auth.reserveProofHash = currentProofHash;
        auth.authorizedBy = msg.sender;
        auth.state = IssuanceState.AUTHORIZED;
        auth.complianceApproved = complianceApproved;
        auth.mintedAt = 0;
        auth.mintTxHash = bytes32(0);

        emit IssuanceAuthorized(depositId, beneficiary, amount, expiresAt);
    }

    // ============================================================
    // Mint from Authorization (Minter Role)
    // ============================================================

    /**
     * @notice Mint tokens using authorized deposit
     * @dev Called by MINTER_ROLE (typically automated minter service)
     * @param depositId Deposit identifier
     */
    function mintFromAuthorization(bytes32 depositId) external onlyRole(MINTER_ROLE) nonReentrant whenNotPaused {
        IssuanceAuthorization storage auth = issuanceAuthorizations[depositId];
        if (auth.depositId == bytes32(0)) revert AuthorizationNotFound(depositId);
        if (auth.state != IssuanceState.AUTHORIZED) revert AuthorizationNotAuthorized(depositId);
        if (block.timestamp > auth.expiresAt) {
            auth.state = IssuanceState.EXPIRED;
            emit IssuanceExpired(depositId);
            revert AuthorizationExpired(depositId, auth.expiresAt, block.timestamp);
        }
        if (!auth.complianceApproved) revert ComplianceNotApproved(depositId);

        // Verify reserve proof hasn't changed (optional but recommended)
        bytes32 currentProofHash = proofOfReserve.latestProofHash();
        // Allow proof hash to be zero initially or match current
        if (auth.reserveProofHash != bytes32(0) && auth.reserveProofHash != currentProofHash) {
            // Reserve state changed - require re-authorization
            revert InvalidReserveProof(auth.reserveProofHash, currentProofHash);
        }

        // Check circuit breaker
        if (proofOfReserve.isStale(7200)) revert CircuitBreakerActive();

        // Check supply cap
        if (token.totalSupply() + auth.amount > 10_000_000_000 * 1e18) {
            revert SupplyCapExceeded(token.totalSupply() + auth.amount, 10_000_000_000 * 1e18);
        }

        // Mint tokens
        token.mint(auth.beneficiary, auth.amount);

        // Update authorization
        auth.state = IssuanceState.MINTED;
        auth.mintedAt = block.timestamp;
        auth.mintTxHash = keccak256(abi.encodePacked(depositId, block.timestamp, msg.sender));
        consumedDepositIds[depositId] = true;

        emit IssuanceMinted(depositId, auth.beneficiary, auth.amount, currentProofHash);
    }

    // ============================================================
    // Revocation & Expiry
    // ============================================================

    /**
     * @notice Revoke an issuance authorization (compliance/sanctions)
     * @dev Called by COMPLIANCE_ROLE or DEFAULT_ADMIN_ROLE
     */
    function revokeAuthorization(bytes32 depositId, string calldata reason)
        external
        onlyRole(COMPLIANCE_ROLE)
        nonReentrant
        whenNotPaused
    {
        IssuanceAuthorization storage auth = issuanceAuthorizations[depositId];
        if (auth.depositId == bytes32(0)) revert AuthorizationNotFound(depositId);
        if (auth.state == IssuanceState.MINTED) revert AuthorizationAlreadyMinted(depositId);
        if (auth.state == IssuanceState.REVOKED) revert InvalidStateTransition(auth.state, IssuanceState.REVOKED);

        auth.state = IssuanceState.REVOKED;
        emit IssuanceRevoked(depositId, msg.sender, reason);
    }

    // ============================================================
    // View Functions
    // ============================================================

    function getAuthorization(bytes32 depositId)
        external
        view
        returns (
            bytes32 depositId_,
            address beneficiary,
            uint256 amount,
            uint256 createdAt,
            uint256 expiresAt,
            bytes32 reserveProofHash,
            address authorizedBy,
            IssuanceState state,
            bool complianceApproved,
            uint256 mintedAt,
            bytes32 mintTxHash
        )
    {
        IssuanceAuthorization storage auth = issuanceAuthorizations[depositId];
        return (
            auth.depositId,
            auth.beneficiary,
            auth.amount,
            auth.createdAt,
            auth.expiresAt,
            auth.reserveProofHash,
            auth.authorizedBy,
            auth.state,
            auth.complianceApproved,
            auth.mintedAt,
            auth.mintTxHash
        );
    }

    function getDepositRecord(bytes32 depositId)
        external
        view
        returns (
            bytes32 depositId_,
            uint256 amountIdr,
            string memory senderBank,
            string memory bankReference,
            uint256 receivedAt,
            bool verified,
            bytes32 proofHash
        )
    {
        DepositRecord storage deposit = depositRecords[depositId];
        return (
            deposit.depositId,
            deposit.amountIdr,
            deposit.senderBank,
            deposit.bankReference,
            deposit.receivedAt,
            deposit.verified,
            deposit.proofHash
        );
    }

    function isDepositConsumed(bytes32 depositId) external view returns (bool) {
        return consumedDepositIds[depositId];
    }

    function getConfig() external view returns (uint256 maxLifetime, uint256 minDelay) {
        return (maxAuthorizationLifetime, minComplianceDelay);
    }

    // ============================================================
    // Admin Configuration
    // ============================================================

    function setMaxAuthorizationLifetime(uint256 lifetime) external onlyRole(DEFAULT_ADMIN_ROLE) {
        require(lifetime >= 1 hours && lifetime <= 168 hours, "Invalid lifetime (1h-168h)");
        uint256 old = maxAuthorizationLifetime;
        maxAuthorizationLifetime = lifetime;
        emit ConfigUpdated("maxAuthorizationLifetime", old, lifetime);
    }

    function setMinComplianceDelay(uint256 delay) external onlyRole(DEFAULT_ADMIN_ROLE) {
        require(delay <= 24 hours, "Max compliance delay 24h");
        uint256 old = minComplianceDelay;
        minComplianceDelay = delay;
        emit ConfigUpdated("minComplianceDelay", old, delay);
    }
}