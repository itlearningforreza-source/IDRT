"""Compatibility shim: reuse services.api blockchain configuration."""
from services.api.blockchain_config import (  # noqa: F401
    CHAINS,
    ChainConfig,
    Environment,
    get_chains_for_environment,
)
