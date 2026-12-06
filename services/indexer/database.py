"""Compatibility shim: reuse services.api database primitives + reserve event."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from services.api.database import (  # noqa: F401
    BridgeEvent,
    TokenEvent,
    get_session_dependency,
    init_db,
)


@dataclass
class ReserveEvent:
    """On-chain reserve event for the indexer."""

    event_type: str
    contract_address: str
    block_number: int
    tx_hash: str
    log_index: int = 0
    timestamp: datetime | None = None
    data: dict[str, Any] = field(default_factory=dict)
