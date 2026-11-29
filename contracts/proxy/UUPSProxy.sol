// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import { IUUPSUpgradeable } from "../interfaces/IUpgradeable.sol";
import { IAccessControl } from "@openzeppelin/contracts/access/IAccessControl.sol";
import { ERC1967Proxy } from "@openzeppelin/contracts/proxy/ERC1967/ERC1967Proxy.sol";
import { ERC1967Utils } from "@openzeppelin/contracts/proxy/ERC1967/ERC1967Utils.sol";
import { IERC1822Proxiable } from "@openzeppelin/contracts/interfaces/draft-IERC1822.sol";

/**
 * @title UUPSProxy
 * @notice UUPS (Universal Upgradeable Proxy Standard) implementation
 * @dev Uses OpenZeppelin's ERC1967Proxy as base, adds authorization checks
 */
contract UUPSProxy is ERC1967Proxy, IUUPSUpgradeable {
    function _msgSender() internal view virtual returns (address) {
        return msg.sender;
    }

    constructor(address implementation_, bytes memory data) ERC1967Proxy(implementation_, data) {
        require(
            IERC1822Proxiable(implementation_).proxiableUUID() == ERC1967Utils.IMPLEMENTATION_SLOT,
            "UUPSProxy: implementation not UUPS compliant"
        );
    }

    /**
     * @notice Upgrade the implementation
     * @param newImplementation Address of new implementation
     * @dev Only callable by address with UPGRADER_ROLE on implementation
     */
    function upgradeTo(address newImplementation) external override onlyUpgrader {
        _authorizeUpgrade(newImplementation);
        ERC1967Utils.upgradeToAndCall(newImplementation, "");
        emit Upgraded(newImplementation);
    }

    /**
     * @notice Upgrade and call initialization function
     * @param newImplementation Address of new implementation
     * @param data Calldata for initialization
     */
    function upgradeToAndCall(address newImplementation, bytes calldata data) external override onlyUpgrader {
        _authorizeUpgrade(newImplementation);
        ERC1967Utils.upgradeToAndCall(newImplementation, data);
        emit Upgraded(newImplementation);
    }

    /**
     * @notice Get current implementation address
     */
    function implementation() external view override returns (address) {
        return ERC1967Utils.getImplementation();
    }

    // Role that may authorize upgrades on the current implementation
    bytes32 public constant UPGRADER_ROLE = keccak256("UPGRADER_ROLE");

    modifier onlyUpgrader() {
        address currentImplementation = ERC1967Utils.getImplementation();
        require(
            IAccessControl(currentImplementation).hasRole(UPGRADER_ROLE, msg.sender),
            "UUPSProxy: caller is not upgrader"
        );
        _;
    }

    /**
     * @notice Authorize upgrade - implemented by logic contract
     */
    function authorizeUpgrade(address newImplementation) external override onlyUpgrader { }

    /**
     * @notice Internal authorize + execute upgrade.
     * @dev No arbitrary delegatecall to the new implementation for authorization;
     *      access is verified via AccessControl on the CURRENT implementation,
     *      and the new implementation must be ERC-1967 UUPS-compliant.
     */
    function _authorizeUpgrade(address newImplementation) internal {
        require(newImplementation != address(0), "UUPSProxy: zero address implementation");
        require(newImplementation.code.length > 0, "UUPSProxy: new implementation is not a contract");
        require(
            IERC1822Proxiable(newImplementation).proxiableUUID() == ERC1967Utils.IMPLEMENTATION_SLOT,
            "UUPSProxy: implementation not UUPS compliant"
        );
        emit UpgradeAuthorized(newImplementation, msg.sender);
    }
}
