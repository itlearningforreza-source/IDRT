"""Compatibility shim: reuse services.api BlockchainManager."""
from services.api.blockchain_manager import (  # noqa: F401
    BlockchainManager,
    get_blockchain_manager,
)
