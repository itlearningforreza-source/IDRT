// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import { IERC20 } from "./IERC20.sol";

/**
 * @title IIDRCToken
 * @notice Extended IDRC token interface with blacklist and mint/burn permissions
 */
interface IIDRCToken is IERC20 {
    // Blacklist functions
    function isBlacklisted(address account) external view returns (bool);
    function blacklist(address account) external;
    function unblacklist(address account) external;

    // Role-based mint/burn
    function mint(address to, uint256 amount) external;
    function burn(uint256 amount) external;
    function burnFrom(address from, uint256 amount) external;

    // Supply cap
    function supplyCap() external view returns (uint256);
    function setSupplyCap(uint256 newCap) external;

    // Reserve proof hash
    function reserveProofHash() external view returns (bytes32);
    function updateReserveProofHash(bytes32 proofHash) external;
}