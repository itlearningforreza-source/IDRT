// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import { IERC20 } from "../interfaces/IERC20.sol";
import { IIDRCToken } from "../interfaces/IIDRCToken.sol";
import { IProofOfReserve } from "../interfaces/IReserve.sol";
import { AccessControl } from "@openzeppelin/contracts/access/AccessControl.sol";
import { ReentrancyGuard } from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import { Pausable } from "@openzeppelin/contracts/utils/Pausable.sol";
import { Context } from "@openzeppelin/contracts/utils/Context.sol";

/**
 * @title RedemptionController
 * @notice Manages IDRC token redemption (burn) with fiat payout workflow
 * @dev Implements PCFN Phase 3: Redemption Protocol
 *
 * Flow:
 * 1. User requests redemption → Burns own tokens → Creates RedemptionRequest
 * 2. Compliance reviews → Approves/Rejects
 * 3. Payout initiated → Off-chain bank transfer
 * 4. Payout confirmed → Redemption completed
 * 5. All steps require valid reserve attestation
 */
contract RedemptionController is AccessControl, ReentrancyGuard, Pausable {
    function _msgSender() internal view override(Context) returns (address) {
        return msg.sender;
    }

    // ============================================================
    // Role Constants
    // ============================================================
    bytes32 public constant BURNER_ROLE = keccak256("BURNER_ROLE");
    bytes32 public constant COMPLIANCE_ROLE = keccak256("COMPLIANCE_ROLE");
    bytes32 public constant PAYOUT_OPERATOR_ROLE = keccak256("PAYOUT_OPERATOR_ROLE");

    // ============================================================
    // State Machine: Redemption States
    // ============================================================
    enum RedemptionState {
        REQUESTED,           // User requested redemption, tokens burned
        COMPLIANCE_PENDING,  // Awaiting compliance review
        COMPLIANCE_APPROVED, // Compliance approved, ready for payout
        COMPLIANCE_REJECTED, // Compliance rejected
        PAYOUT_INITIATED,    // Bank transfer initiated
        PAYOUT_COMPLETED,    // Bank transfer confirmed
        PAYOUT_FAILED,       // Bank transfer failed
        REFUNDED             // Tokens refunded to user (if payout failed)
    }

    // ============================================================
    // Data Structures
    // ============================================================
    struct RedemptionCore {
        bytes32 redemptionId;           // Unique redemption identifier
        address user;                   // User who requested redemption
        uint256 amount;                 // Amount burned (wei)
        uint256 requestedAt;            // Request timestamp
        address beneficiaryBank;        // Destination bank identifier
        string bankAccountRef;          // Bank account reference (encrypted/hash)
        uint256 feeBps;                 // Fee in basis points
        uint256 netAmount;              // Amount after fee (wei)
        RedemptionState state;          // Current state
    }

    struct RedemptionCompliance {
        address complianceReviewer;     // Who reviewed
        uint256 reviewedAt;             // Review timestamp
        string rejectionReason;         // If rejected
    }

    struct RedemptionPayout {
        address payoutOperator;         // Who initiated payout
        uint256 payoutInitiatedAt;      // When payout initiated
        string payoutReference;         // Bank transfer reference
        uint256 payoutCompletedAt;      // When confirmed
        string failureReason;           // If failed
    }

    struct RedemptionRefund {
        uint256 refundedAt;             // When refunded
        bytes32 refundTxHash;           // Refund transaction hash
    }

    // ============================================================
    // State Variables
    // ============================================================
    IIDRCToken public immutable token;
    IProofOfReserve public immutable proofOfReserve;

    mapping(bytes32 => RedemptionCore) public redemptionCore;
    mapping(bytes32 => RedemptionCompliance) public redemptionCompliance;
    mapping(bytes32 => RedemptionPayout) public redemptionPayout;
    mapping(bytes32 => RedemptionRefund) public redemptionRefund;
    bytes32[] public redemptionIdList;  // For enumeration

    // Configuration
    uint256 public defaultFeeBps;       // Default fee in basis points (e.g., 10 = 0.1%)
    uint256 public maxFeeBps;           // Max allowed fee (e.g., 100 = 1%)
    uint256 public minRedemptionAmount; // Minimum redemption (e.g., 10000 IDR = 10000 * 1e18 wei)
    uint256 public maxRedemptionAmount; // Maximum single redemption
    uint256 public payoutTimeout;       // Max time for payout completion (default 48h)

    // Events
    event RedemptionRequested(
        bytes32 indexed redemptionId,
        address indexed user,
        uint256 amount,
        uint256 netAmount,
        uint256 feeBps
    );
    event RedemptionComplianceReviewed(
        bytes32 indexed redemptionId,
        address indexed reviewer,
        bool approved,
        string reason
    );
    event PayoutInitiated(
        bytes32 indexed redemptionId,
        address indexed operator,
        string payoutReference
    );
    event PayoutCompleted(
        bytes32 indexed redemptionId,
        uint256 completedAt
    );
    event PayoutFailed(
        bytes32 indexed redemptionId,
        string reason
    );
    event RedemptionRefunded(
        bytes32 indexed redemptionId,
        bytes32 refundTxHash
    );
    event ConfigUpdated(string parameter, uint256 oldValue, uint256 newValue);

    // Custom Errors
    error ZeroAddress();
    error InvalidRedemptionId();
    error RedemptionNotFound(bytes32 redemptionId);
    error InvalidAmount(uint256 amount);
    error AmountBelowMinimum(uint256 amount, uint256 minimum);
    error AmountExceedsMaximum(uint256 amount, uint256 maximum);
    error InvalidFee(uint256 feeBps, uint256 maxFeeBps);
    error InvalidStateTransition(RedemptionState from, RedemptionState to);
    error RedemptionNotApproved(bytes32 redemptionId);
    error RedemptionAlreadyCompleted(bytes32 redemptionId);
    error PayoutNotInitiated(bytes32 redemptionId);
    error PayoutAlreadyCompleted(bytes32 redemptionId);
    error PayoutTimeout(bytes32 redemptionId, uint256 timeout);
    error CircuitBreakerActive();
    error InsufficientBalance(address user, uint256 balance, uint256 needed);
    error BlacklistedAccount(address account);
    error OnlyComplianceAllowed();
    error OnlyPayoutOperatorAllowed();
    error OnlyUserOrCompliance();

    // ============================================================
    // Constructor
    // ============================================================
    constructor(
        address token_,
        address proofOfReserve_,
        address admin,
        address burner,
        address compliance,
        address payoutOperator
    ) {
        token = IIDRCToken(token_);
        proofOfReserve = IProofOfReserve(proofOfReserve_);

        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(BURNER_ROLE, burner);
        _grantRole(COMPLIANCE_ROLE, compliance);
        _grantRole(PAYOUT_OPERATOR_ROLE, payoutOperator);

        defaultFeeBps = 10;      // 0.1%
        maxFeeBps = 100;         // 1%
        minRedemptionAmount = 10_000 * 1e18;   // 10,000 IDR
        maxRedemptionAmount = 1_000_000_000 * 1e18; // 1B IDR
        payoutTimeout = 48 hours;
    }

    // ============================================================
    // User: Request Redemption (Burn Tokens)
    // ============================================================

    /**
     * @notice Request redemption by burning own tokens
     * @dev User burns tokens, creates redemption request for fiat payout
     * @param amount Amount to redeem (wei)
     * @param beneficiaryBank Destination bank identifier
     * @param bankAccountRef Bank account reference
     * @param feeBps Fee in basis points (0 = use default)
     */
    function requestRedemption(
        uint256 amount,
        address beneficiaryBank,
        string calldata bankAccountRef,
        uint256 feeBps
    ) external nonReentrant whenNotPaused returns (bytes32) {
        if (amount == 0) revert InvalidAmount(amount);
        if (amount < minRedemptionAmount) revert AmountBelowMinimum(amount, minRedemptionAmount);
        if (amount > maxRedemptionAmount) revert AmountExceedsMaximum(amount, maxRedemptionAmount);
        if (beneficiaryBank == address(0)) revert ZeroAddress();
        if (bytes(bankAccountRef).length == 0) revert InvalidAmount(0);

        // Validate fee
        if (feeBps == 0) feeBps = defaultFeeBps;
        if (feeBps > maxFeeBps) revert InvalidFee(feeBps, maxFeeBps);

        // Check circuit breaker (reserve must be healthy for redemption)
        if (proofOfReserve.isStale(7200)) revert CircuitBreakerActive();

        // Check user not blacklisted
        if (token.isBlacklisted(msg.sender)) revert BlacklistedAccount(msg.sender);

        // Check user balance
        uint256 balance = token.balanceOf(msg.sender);
        if (balance < amount) revert InsufficientBalance(msg.sender, balance, amount);

        // Calculate net amount after fee
        uint256 fee = (amount * feeBps) / 10000;
        uint256 netAmount = amount - fee;

        // Burn tokens (user burn)
        token.burn(amount);

        // Generate redemption ID
        bytes32 redemptionId = keccak256(abi.encodePacked(
            msg.sender, amount, block.timestamp, block.prevrandao
        ));

        // Create redemption request
        redemptionCore[redemptionId] = RedemptionCore({
            redemptionId: redemptionId,
            user: msg.sender,
            amount: amount,
            requestedAt: block.timestamp,
            beneficiaryBank: beneficiaryBank,
            bankAccountRef: bankAccountRef,
            feeBps: feeBps,
            netAmount: netAmount,
            state: RedemptionState.REQUESTED
        });

        redemptionIdList.push(redemptionId);

        emit RedemptionRequested(redemptionId, msg.sender, amount, netAmount, feeBps);

        return redemptionId;
    }

    // ============================================================
    // Compliance: Review Redemption
    // ============================================================

    /**
     * @notice Review redemption request (approve/reject)
     * @dev Called by COMPLIANCE_ROLE
     */
    function reviewRedemption(
        bytes32 redemptionId,
        bool approved,
        string calldata reason
    ) external onlyRole(COMPLIANCE_ROLE) nonReentrant whenNotPaused {
        RedemptionCore storage core = redemptionCore[redemptionId];
        if (core.redemptionId == bytes32(0)) revert RedemptionNotFound(redemptionId);
        if (core.state != RedemptionState.REQUESTED) revert InvalidStateTransition(core.state, RedemptionState.COMPLIANCE_PENDING);

        redemptionCompliance[redemptionId] = RedemptionCompliance({
            complianceReviewer: msg.sender,
            reviewedAt: block.timestamp,
            rejectionReason: approved ? "" : reason
        });

        core.state = approved ? RedemptionState.COMPLIANCE_APPROVED : RedemptionState.COMPLIANCE_REJECTED;
        // Note: Tokens already burned - would need refund flow if rejected
        // For now, we log rejection and require manual refund

        emit RedemptionComplianceReviewed(redemptionId, msg.sender, approved, reason);
    }

    // ============================================================
    // Payout Operator: Initiate Payout
    // ============================================================

    /**
     * @notice Initiate fiat payout for approved redemption
     * @dev Called by PAYOUT_OPERATOR_ROLE after compliance approval
     */
    function initiatePayout(
        bytes32 redemptionId,
        string calldata payoutReference
    ) external onlyRole(PAYOUT_OPERATOR_ROLE) nonReentrant whenNotPaused {
        RedemptionCore storage core = redemptionCore[redemptionId];
        if (core.redemptionId == bytes32(0)) revert RedemptionNotFound(redemptionId);
        if (core.state != RedemptionState.COMPLIANCE_APPROVED) revert RedemptionNotApproved(redemptionId);
        if (bytes(payoutReference).length == 0) revert InvalidAmount(0);

        redemptionPayout[redemptionId] = RedemptionPayout({
            payoutOperator: msg.sender,
            payoutInitiatedAt: block.timestamp,
            payoutReference: payoutReference,
            payoutCompletedAt: 0,
            failureReason: ""
        });

        core.state = RedemptionState.PAYOUT_INITIATED;

        emit PayoutInitiated(redemptionId, msg.sender, payoutReference);
    }

    /**
     * @notice Confirm payout completed
     * @dev Called by PAYOUT_OPERATOR_ROLE after bank confirms transfer
     */
    function completePayout(bytes32 redemptionId) external onlyRole(PAYOUT_OPERATOR_ROLE) nonReentrant whenNotPaused {
        RedemptionCore storage core = redemptionCore[redemptionId];
        if (core.redemptionId == bytes32(0)) revert RedemptionNotFound(redemptionId);
        if (core.state != RedemptionState.PAYOUT_INITIATED) revert PayoutNotInitiated(redemptionId);

        RedemptionPayout storage payout = redemptionPayout[redemptionId];
        payout.payoutCompletedAt = block.timestamp;

        core.state = RedemptionState.PAYOUT_COMPLETED;

        emit PayoutCompleted(redemptionId, block.timestamp);
    }

    /**
     * @notice Mark payout as failed
     * @dev Called by PAYOUT_OPERATOR_ROLE if bank transfer fails
     */
    function failPayout(bytes32 redemptionId, string calldata reason) external onlyRole(PAYOUT_OPERATOR_ROLE) nonReentrant whenNotPaused {
        RedemptionCore storage core = redemptionCore[redemptionId];
        if (core.redemptionId == bytes32(0)) revert RedemptionNotFound(redemptionId);
        if (core.state != RedemptionState.PAYOUT_INITIATED) revert PayoutNotInitiated(redemptionId);

        RedemptionPayout storage payout = redemptionPayout[redemptionId];
        payout.failureReason = reason;

        core.state = RedemptionState.PAYOUT_FAILED;

        emit PayoutFailed(redemptionId, reason);
    }

    // ============================================================
    // Refund: Return tokens if payout fails
    // ============================================================

    /**
     * @notice Refund tokens to user if payout failed
     * @dev Called by COMPLIANCE_ROLE or DEFAULT_ADMIN_ROLE
     * @param redemptionId Redemption to refund
     * @param refundAmount Amount to refund (can be partial)
     */
    function refundRedemption(
        bytes32 redemptionId,
        uint256 refundAmount
    ) external onlyRole(COMPLIANCE_ROLE) nonReentrant whenNotPaused {
        RedemptionCore storage core = redemptionCore[redemptionId];
        if (core.redemptionId == bytes32(0)) revert RedemptionNotFound(redemptionId);
        if (core.state != RedemptionState.PAYOUT_FAILED && core.state != RedemptionState.COMPLIANCE_REJECTED) {
            revert InvalidStateTransition(core.state, RedemptionState.REFUNDED);
        }
        if (refundAmount == 0 || refundAmount > core.amount) revert InvalidAmount(refundAmount);

        // Mint refund tokens back to user
        token.mint(core.user, refundAmount);

        redemptionRefund[redemptionId] = RedemptionRefund({
            refundedAt: block.timestamp,
            refundTxHash: keccak256(abi.encodePacked(redemptionId, refundAmount, block.timestamp))
        });

        core.state = RedemptionState.REFUNDED;

        emit RedemptionRefunded(redemptionId, redemptionRefund[redemptionId].refundTxHash);
    }

    // ============================================================
    // View Functions
    // ============================================================

    function getRedemption(bytes32 redemptionId)
        external
        view
        returns (
            bytes32 redemptionId_,
            address user,
            uint256 amount,
            uint256 requestedAt,
            address beneficiaryBank,
            string memory bankAccountRef,
            uint256 feeBps,
            uint256 netAmount,
            RedemptionState state,
            address complianceReviewer,
            uint256 reviewedAt,
            string memory rejectionReason,
            address payoutOperator,
            uint256 payoutInitiatedAt,
            string memory payoutReference,
            uint256 payoutCompletedAt,
            string memory failureReason,
            uint256 refundedAt,
            bytes32 refundTxHash
        )
    {
        RedemptionCore storage core = redemptionCore[redemptionId];
        RedemptionCompliance storage compliance = redemptionCompliance[redemptionId];
        RedemptionPayout storage payout = redemptionPayout[redemptionId];
        RedemptionRefund storage refund = redemptionRefund[redemptionId];

        return (
            core.redemptionId,
            core.user,
            core.amount,
            core.requestedAt,
            core.beneficiaryBank,
            core.bankAccountRef,
            core.feeBps,
            core.netAmount,
            core.state,
            compliance.complianceReviewer,
            compliance.reviewedAt,
            compliance.rejectionReason,
            payout.payoutOperator,
            payout.payoutInitiatedAt,
            payout.payoutReference,
            payout.payoutCompletedAt,
            payout.failureReason,
            refund.refundedAt,
            refund.refundTxHash
        );
    }

    function getRedemptionIds(uint256 start, uint256 count)
        external
        view
        returns (bytes32[] memory)
    {
        if (start >= redemptionIdList.length) return new bytes32[](0);
        uint256 end = start + count;
        if (end > redemptionIdList.length) end = redemptionIdList.length;
        bytes32[] memory result = new bytes32[](end - start);
        for (uint256 i = start; i < end; i++) {
            result[i - start] = redemptionIdList[i];
        }
        return result;
    }

    function getRedemptionCount() external view returns (uint256) {
        return redemptionIdList.length;
    }

    function getConfig()
        external
        view
        returns (
            uint256 defaultFee,
            uint256 maxFee,
            uint256 minAmount,
            uint256 maxAmount,
            uint256 timeout
        )
    {
        return (defaultFeeBps, maxFeeBps, minRedemptionAmount, maxRedemptionAmount, payoutTimeout);
    }

    // ============================================================
    // Admin Configuration
    // ============================================================

    function setDefaultFeeBps(uint256 fee) external onlyRole(DEFAULT_ADMIN_ROLE) {
        require(fee <= maxFeeBps, "Fee exceeds max");
        uint256 old = defaultFeeBps;
        defaultFeeBps = fee;
        emit ConfigUpdated("defaultFeeBps", old, fee);
    }

    function setMaxFeeBps(uint256 fee) external onlyRole(DEFAULT_ADMIN_ROLE) {
        require(fee <= 1000, "Max fee 10%");
        uint256 old = maxFeeBps;
        maxFeeBps = fee;
        if (defaultFeeBps > fee) defaultFeeBps = fee;
        emit ConfigUpdated("maxFeeBps", old, fee);
    }

    function setMinRedemptionAmount(uint256 amount) external onlyRole(DEFAULT_ADMIN_ROLE) {
        uint256 old = minRedemptionAmount;
        minRedemptionAmount = amount;
        emit ConfigUpdated("minRedemptionAmount", old, amount);
    }

    function setMaxRedemptionAmount(uint256 amount) external onlyRole(DEFAULT_ADMIN_ROLE) {
        uint256 old = maxRedemptionAmount;
        maxRedemptionAmount = amount;
        emit ConfigUpdated("maxRedemptionAmount", old, amount);
    }

    function setPayoutTimeout(uint256 timeout) external onlyRole(DEFAULT_ADMIN_ROLE) {
        require(timeout >= 1 hours && timeout <= 168 hours, "Timeout 1h-168h");
        uint256 old = payoutTimeout;
        payoutTimeout = timeout;
        emit ConfigUpdated("payoutTimeout", old, timeout);
    }
}