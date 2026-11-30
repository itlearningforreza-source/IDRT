// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import { Test, console } from "forge-std/Test.sol";
import { IDRCToken } from "../contracts/token/IDRCToken.sol";
import { MultisigWallet } from "../contracts/multisig/MultisigWallet.sol";
import { ProofOfReserve } from "../contracts/reserve/ProofOfReserve.sol";
import { BridgeVault } from "../contracts/bridge/BridgeVault.sol";
import { BridgeRelayer } from "../contracts/bridge/BridgeRelayer.sol";

contract IDRCTokenTest is Test {
    IDRCToken token;
    MultisigWallet multisig;
    ProofOfReserve reserve;
    BridgeVault vault;
    BridgeRelayer relayer;

    address admin;
    address minter;
    address burner;
    address pauser;
    address blacklister;
    address oracle;
    address relayerAddr;
    // Use addresses with known private keys for permit tests
    address user1;
    address user2;
    address[] signers;

    function setUp() public {
        // Remember keys for addresses we need to sign with
        // Using simple private keys for testing - the address is derived from the private key
        user1 = vm.addr(uint256(0x10)); // address derived from private key 0x10
        user2 = vm.addr(uint256(0x11)); // address derived from private key 0x11
        admin = vm.addr(uint256(0x1));
        minter = vm.addr(uint256(0x2));
        burner = vm.addr(uint256(0x3));
        pauser = vm.addr(uint256(0x4));
        blacklister = vm.addr(uint256(0x5));
        oracle = vm.addr(uint256(0x6));
        relayerAddr = vm.addr(uint256(0x7));

        // Remember the private keys for signing
        vm.rememberKey(uint256(0x10)); // user1
        vm.rememberKey(uint256(0x11)); // user2
        vm.rememberKey(uint256(0x1)); // admin
        vm.rememberKey(uint256(0x2)); // minter
        vm.rememberKey(uint256(0x3)); // burner
        vm.rememberKey(uint256(0x4)); // pauser
        vm.rememberKey(uint256(0x5)); // blacklister
        vm.rememberKey(uint256(0x6)); // oracle
        vm.rememberKey(uint256(0x7)); // relayerAddr

        signers = [admin, minter, burner];

        vm.startPrank(admin);

        // Deploy Multisig
        multisig = new MultisigWallet(signers, 2, 3600); // 2-of-3, 1 hour timelock

        // Deploy implementation contracts (using constructor - no proxy in these tests)
        token = new IDRCToken();
        token.initialize(
            "IDR Coin", "IDRC", admin, minter, pauser, admin, burner, blacklister, 10_000_000_000 * 10 ** 18
        );

        address[] memory oracleSigners = new address[](1);
        oracleSigners[0] = oracle;
        reserve = new ProofOfReserve(admin, oracleSigners, 1);
        vault = new BridgeVault(1, relayerAddr);
        relayer = new BridgeRelayer(relayerAddr);

        // Grant roles to bridge contracts
        bytes32 MINTER_ROLE = token.MINTER_ROLE();
        bytes32 BURNER_ROLE = token.BURNER_ROLE();
        bytes32 PAUSER_ROLE = token.PAUSER_ROLE();
        token.grantRole(MINTER_ROLE, address(vault));
        token.grantRole(BURNER_ROLE, address(vault));
        token.grantRole(MINTER_ROLE, address(relayer));

        // Grant MINTER_ROLE and PAUSER_ROLE to multisig for multisig execution tests
        token.grantRole(MINTER_ROLE, address(multisig));
        token.grantRole(PAUSER_ROLE, address(multisig));

        vm.stopPrank();
    }

    // ===========================================
    // BASIC ERC20 TESTS
    // ===========================================

    function testNameAndSymbol() public {
        assertEq(token.name(), "IDR Coin");
        assertEq(token.symbol(), "IDRC");
        assertEq(token.decimals(), 18);
    }

    function testTotalSupplyZeroInitially() public {
        assertEq(token.totalSupply(), 0);
    }

    function testMintIncreasesSupplyAndBalance() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        assertEq(token.totalSupply(), 1000 ether);
        assertEq(token.balanceOf(user1), 1000 ether);
    }

    function testBurnDecreasesSupplyAndBalance() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        vm.prank(burner);
        token.issuerBurn(user1, 500 ether);

        assertEq(token.totalSupply(), 500 ether);
        assertEq(token.balanceOf(user1), 500 ether);
    }

    function testTransfer() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        vm.prank(user1);
        token.transfer(user2, 300 ether);

        assertEq(token.balanceOf(user1), 700 ether);
        assertEq(token.balanceOf(user2), 300 ether);
    }

    function testTransferFrom() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        vm.prank(user1);
        token.approve(user2, 500 ether);

        vm.prank(user2);
        token.transferFrom(user1, user2, 300 ether);

        assertEq(token.balanceOf(user1), 700 ether);
        assertEq(token.balanceOf(user2), 300 ether);
        assertEq(token.allowance(user1, user2), 200 ether);
    }

    // ===========================================
    // EIP-2612 PERMIT TESTS
    // ===========================================

    function testPermit() public {
        // Setup: mint tokens to user1
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        // Create permit signature
        uint256 nonce = token.nonces(user1);
        uint256 deadline = block.timestamp + 3600;
        uint256 value = 500 ether;

        // Domain separator
        bytes32 domainSeparator = token.DOMAIN_SEPARATOR();

        // Build permit struct hash
        bytes32 structHash = keccak256(
            abi.encode(
                keccak256("Permit(address owner,address spender,uint256 value,uint256 nonce,uint256 deadline)"),
                user1,
                user2,
                value,
                nonce,
                deadline
            )
        );

        // EIP-712 digest
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", domainSeparator, structHash));

        // Sign with user1's private key
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(user1, digest);

        // Execute permit
        vm.prank(user2);
        token.permit(user1, user2, value, deadline, v, r, s);

        // Verify allowance was set
        assertEq(token.allowance(user1, user2), value);
        assertEq(token.nonces(user1), nonce + 1);
    }

    function testPermitExpired() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        uint256 nonce = token.nonces(user1);
        uint256 deadline = block.timestamp - 1; // Expired
        uint256 value = 500 ether;

        bytes32 domainSeparator = token.DOMAIN_SEPARATOR();
        bytes32 structHash = keccak256(
            abi.encode(
                keccak256("Permit(address owner,address spender,uint256 value,uint256 nonce,uint256 deadline)"),
                user1,
                user2,
                value,
                nonce,
                deadline
            )
        );
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", domainSeparator, structHash));
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(user1, digest);

        vm.prank(user2);
        vm.expectRevert(IDRCToken.PermitExpired.selector);
        token.permit(user1, user2, value, deadline, v, r, s);
    }

    function testPermitInvalidSignature() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        uint256 nonce = token.nonces(user1);
        uint256 deadline = block.timestamp + 3600;
        uint256 value = 500 ether;

        bytes32 domainSeparator = token.DOMAIN_SEPARATOR();
        bytes32 structHash = keccak256(
            abi.encode(
                keccak256("Permit(address owner,address spender,uint256 value,uint256 nonce,uint256 deadline)"),
                user1,
                user2,
                value,
                nonce,
                deadline
            )
        );
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", domainSeparator, structHash));
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(user1, digest);

        // Corrupt the signature
        bytes32 badR = r ^ bytes32(uint256(0x1));

        vm.prank(user2);
        vm.expectRevert(abi.encodeWithSelector(IDRCToken.InvalidSignature.selector, "invalid signer"));
        token.permit(user1, user2, value, deadline, v, badR, s);
    }

    function testPermitReplayProtection() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        uint256 nonce = token.nonces(user1);
        uint256 deadline = block.timestamp + 3600;
        uint256 value = 500 ether;

        bytes32 domainSeparator = token.DOMAIN_SEPARATOR();
        bytes32 structHash = keccak256(
            abi.encode(
                keccak256("Permit(address owner,address spender,uint256 value,uint256 nonce,uint256 deadline)"),
                user1,
                user2,
                value,
                nonce,
                deadline
            )
        );
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", domainSeparator, structHash));
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(user1, digest);

        // First permit - should succeed
        vm.prank(user2);
        token.permit(user1, user2, value, deadline, v, r, s);
        assertEq(token.allowance(user1, user2), value);

        // Second permit with same nonce - should fail
        vm.prank(user2);
        vm.expectRevert(abi.encodeWithSelector(IDRCToken.InvalidSignature.selector, "invalid signer"));
        token.permit(user1, user2, value, deadline, v, r, s);
    }

    function testPermitHighS() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        uint256 nonce = token.nonces(user1);
        uint256 deadline = block.timestamp + 3600;
        uint256 value = 500 ether;

        bytes32 domainSeparator = token.DOMAIN_SEPARATOR();
        bytes32 structHash = keccak256(
            abi.encode(
                keccak256("Permit(address owner,address spender,uint256 value,uint256 nonce,uint256 deadline)"),
                user1,
                user2,
                value,
                nonce,
                deadline
            )
        );
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", domainSeparator, structHash));
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(user1, digest);

        // Create high-s signature by using secp256k1n - s
        bytes32 highS =
            bytes32(uint256(0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141) - uint256(s));

        vm.prank(user2);
        vm.expectRevert(abi.encodeWithSelector(IDRCToken.InvalidSignature.selector, "high s"));
        token.permit(user1, user2, value, deadline, v, r, highS);
    }

    function testPermitInvalidV() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        uint256 nonce = token.nonces(user1);
        uint256 deadline = block.timestamp + 3600;
        uint256 value = 500 ether;

        bytes32 domainSeparator = token.DOMAIN_SEPARATOR();
        bytes32 structHash = keccak256(
            abi.encode(
                keccak256("Permit(address owner,address spender,uint256 value,uint256 nonce,uint256 deadline)"),
                user1,
                user2,
                value,
                nonce,
                deadline
            )
        );
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", domainSeparator, structHash));
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(user1, digest);

        // Use invalid v value
        vm.prank(user2);
        vm.expectRevert(abi.encodeWithSelector(IDRCToken.InvalidSignature.selector, "invalid v"));
        token.permit(user1, user2, value, deadline, 29, r, s);
    }

    // ===========================================
    // PAUSING TESTS
    // ===========================================

    function testPauseAndUnpause() public {
        assertEq(token.paused(), false);

        vm.prank(pauser);
        token.pause();
        assertEq(token.paused(), true);

        vm.prank(pauser);
        token.unpause();
        assertEq(token.paused(), false);
    }

    function testTransferWhenPausedReverts() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        vm.prank(pauser);
        token.pause();

        vm.prank(user1);
        vm.expectRevert(); // EnforcedPause from Pausable
        token.transfer(user2, 100 ether);
    }

    function testMintWhenPausedReverts() public {
        vm.prank(pauser);
        token.pause();

        vm.prank(minter);
        vm.expectRevert(); // EnforcedPause from Pausable
        token.mint(user1, 100 ether);
    }

    function testBurnWhenPausedReverts() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        vm.prank(pauser);
        token.pause();

        vm.prank(burner);
        vm.expectRevert(); // EnforcedPause from Pausable
        token.issuerBurn(user1, 100 ether);
    }

    // ===========================================
    // BLACKLIST TESTS
    // ===========================================

    function testBlacklistAndUnblacklist() public {
        assertEq(token.isBlacklisted(user1), false);

        vm.prank(blacklister);
        token.blacklist(user1);
        assertEq(token.isBlacklisted(user1), true);

        vm.prank(blacklister);
        token.unblacklist(user1);
        assertEq(token.isBlacklisted(user1), false);
    }

    function testTransferFromBlacklistedReverts() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        vm.prank(blacklister);
        token.blacklist(user1);

        vm.prank(user1);
        vm.expectRevert();
        token.transfer(user2, 100 ether);
    }

    function testTransferToBlacklistedReverts() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        vm.prank(blacklister);
        token.blacklist(user2);

        vm.prank(user1);
        vm.expectRevert();
        token.transfer(user2, 100 ether);
    }

    function testMintToBlacklistedReverts() public {
        vm.prank(blacklister);
        token.blacklist(user1);

        vm.prank(minter);
        vm.expectRevert();
        token.mint(user1, 100 ether);
    }

    // ===========================================
    // ACCESS CONTROL TESTS
    // ===========================================

    function testOnlyMinterCanMint() public {
        vm.prank(user1);
        vm.expectRevert();
        token.mint(user1, 100 ether);
    }

    function testOnlyBurnerCanBurn() public {
        vm.prank(minter);
        token.mint(user1, 1000 ether);

        vm.prank(user1);
        vm.expectRevert();
        token.issuerBurn(user1, 100 ether);
    }

    function testOnlyPauserCanPause() public {
        vm.prank(user1);
        vm.expectRevert();
        token.pause();
    }

    function testOnlyBlacklisterCanBlacklist() public {
        vm.prank(user1);
        vm.expectRevert();
        token.blacklist(user2);
    }

    function testRoleHierarchy() public {
        bytes32 DEFAULT_ADMIN_ROLE = token.DEFAULT_ADMIN_ROLE();
        bytes32 MINTER_ROLE = token.MINTER_ROLE();

        // Admin should be able to grant minter role
        vm.prank(admin);
        token.grantRole(MINTER_ROLE, user1);

        assertEq(token.hasRole(MINTER_ROLE, user1), true);

        // User1 can now mint
        vm.prank(user1);
        token.mint(user2, 100 ether);
        assertEq(token.balanceOf(user2), 100 ether);
    }

    // ===========================================
    // MULTISIG INTEGRATION TESTS
    // ===========================================

    function testMultisigCanExecuteMint() public {
        // Propose mint via multisig
        bytes memory data = abi.encodeWithSignature("mint(address,uint256)", user1, 1000 ether);

        // Signer 1 submits
        vm.prank(signers[0]);
        multisig.submitTransaction(address(token), 0, data);

        // Signer 2 confirms
        vm.prank(signers[1]);
        multisig.confirmTransaction(0);

        // Wait for timelock
        vm.warp(block.timestamp + 3600);

        // Signer 3 executes
        vm.prank(signers[2]);
        multisig.executeTransaction(0);

        assertEq(token.balanceOf(user1), 1000 ether);
        assertEq(token.totalSupply(), 1000 ether);
    }

    function testMultisigCanExecutePause() public {
        bytes memory data = abi.encodeWithSignature("pause()");

        vm.prank(signers[0]);
        multisig.submitTransaction(address(token), 0, data);

        vm.prank(signers[1]);
        multisig.confirmTransaction(0);

        vm.warp(block.timestamp + 3600);

        vm.prank(signers[2]);
        multisig.executeTransaction(0);

        assertEq(token.paused(), true);
    }

    // ===========================================
    // RESERVE PROOF TESTS
    // ===========================================

    function testUpdateReserveProof() public {
        vm.prank(admin);
        token.updateReserveProof(keccak256("reserve-proof-hash-1"));

        assertEq(token.reserveProofHash(), keccak256("reserve-proof-hash-1"));
    }

    function testReserveProofUpdateEmitsEvent() public {
        vm.prank(admin);
        bytes32 newHash = keccak256("reserve-proof-hash-2");

        vm.expectEmit(true, true, false, true);
        emit IDRCToken.ReserveProofUpdated(newHash);

        token.updateReserveProof(newHash);
    }

    // ===========================================
    // BRIDGE TESTS
    // ===========================================

    function testBridgeBurnAndMint() public {
        // This test would require full bridge setup
        // Testing burn on source and mint on destination
    }

    // ===========================================
    // EDGE CASES
    // ===========================================

    function testMintZeroAmount() public {
        vm.prank(minter);
        vm.expectRevert(IDRCToken.ZeroAmount.selector);
        token.mint(user1, 0);
    }

    function testBurnZeroAmount() public {
        vm.prank(minter);
        token.mint(user1, 100 ether);

        vm.prank(burner);
        vm.expectRevert(IDRCToken.ZeroAmount.selector);
        token.issuerBurn(user1, 0);
    }

    function testTransferToZeroAddress() public {
        vm.prank(minter);
        token.mint(user1, 100 ether);

        vm.prank(user1);
        vm.expectRevert();
        token.transfer(address(0), 50 ether);
    }

    function testBurnFromZeroAddress() public {
        vm.prank(burner);
        vm.expectRevert();
        token.issuerBurn(address(0), 50 ether);
    }

    function testApproveZeroAddressReverts() public {
        vm.prank(user1);
        vm.expectRevert(); // ERC20InvalidSpender
        token.approve(address(0), 100 ether);
    }
}
