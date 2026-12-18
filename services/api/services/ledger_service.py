"""
Ledger Service - Double-entry accounting for IDRC financial operations
Handles journal entries, reconciliation, and financial snapshots
Integrates with on-chain data via indexer and blockchain manager
"""
import hashlib
import json
import logging
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
from typing import List, Optional, Tuple, Dict, Any
from uuid import UUID

from sqlalchemy import select, func, and_, desc, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..database import (
    Account, AccountType, JournalEntry, JournalLine, EntryStatus,
    Reconciliation, FinancialSnapshot, TokenEvent, ReserveEvent, BridgeEvent
)
from ..blockchain_manager import get_blockchain_manager
from ..indexer.indexer import get_event_indexer
from ..blockchain_config import Environment

logger = logging.getLogger(__name__)


class LedgerService:
    """Double-entry ledger service for IDRC financial operations"""
    
    # Chart of Accounts Codes
    # Assets (1xxx)
    ACCOUNT_BANK_RESERVE = "1010"           # Fiat reserve at bank custodian
    ACCOUNT_CUSTOMER_LIABILITY_RESERVE = "1020"  # Reserve backing customer tokens
    ACCOUNT_OPERATIONAL_CASH = "1030"       # Company operational funds
    ACCOUNT_FEE_REVENUE_RESERVE = "1040"    # Accumulated fee revenue
    ACCOUNT_PENDING_DEPOSITS = "1050"       # Deposits received, not yet minted
    ACCOUNT_ENCUMBERED_RESERVE = "1060"     # Legally encumbered (sanctions, holds)
    
    # Liabilities (2xxx)
    ACCOUNT_TOKEN_LIABILITY = "2010"        # Total IDRC tokens outstanding (customer liability)
    ACCOUNT_PENDING_WITHDRAWALS = "2020"    # Burned tokens awaiting fiat payout
    
    # Equity (3xxx)
    ACCOUNT_RETAINED_EARNINGS = "3010"
    
    # Revenue (4xxx)
    ACCOUNT_MINT_FEE_REVENUE = "4010"
    ACCOUNT_BURN_FEE_REVENUE = "4020"
    ACCOUNT_BRIDGE_FEE_REVENUE = "4030"
    
    # Expense (5xxx)
    ACCOUNT_OPERATIONAL_EXPENSE = "5010"

    def __init__(self, session: AsyncSession):
        self.session = session

    # ============================================================
    # Account Management
    # ============================================================

    async def get_or_create_account(self, code: str, name: str, type: AccountType, 
                                     parent_code: Optional[str] = None) -> Account:
        """Get existing account or create new one"""
        stmt = select(Account).where(Account.code == code)
        result = await self.session.execute(stmt)
        account = result.scalar_one_or_none()
        
        if account:
            return account
        
        parent_id = None
        if parent_code:
            parent_stmt = select(Account).where(Account.code == parent_code)
            parent_result = await self.session.execute(parent_stmt)
            parent = parent_result.scalar_one_or_none()
            if parent:
                parent_id = parent.id
        
        account = Account(
            code=code,
            name=name,
            type=type,
            parent_id=parent_id
        )
        self.session.add(account)
        await self.session.flush()
        return account

    async def initialize_chart_of_accounts(self) -> List[Account]:
        """Initialize the standard chart of accounts for IDRC"""
        accounts = []
        
        # Asset accounts
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_BANK_RESERVE, "Bank Reserve (Custodian)", AccountType.ASSET
        ))
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_CUSTOMER_LIABILITY_RESERVE, "Customer Liability Reserve", AccountType.ASSET,
            parent_code=self.ACCOUNT_BANK_RESERVE
        ))
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_OPERATIONAL_CASH, "Operational Cash", AccountType.ASSET,
            parent_code=self.ACCOUNT_BANK_RESERVE
        ))
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_FEE_REVENUE_RESERVE, "Fee Revenue Reserve", AccountType.ASSET,
            parent_code=self.ACCOUNT_BANK_RESERVE
        ))
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_PENDING_DEPOSITS, "Pending Deposits", AccountType.ASSET
        ))
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_ENCUMBERED_RESERVE, "Encumbered Reserve", AccountType.ASSET
        ))
        
        # Liability accounts
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_TOKEN_LIABILITY, "Token Liability (Customer)", AccountType.LIABILITY
        ))
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_PENDING_WITHDRAWALS, "Pending Withdrawals", AccountType.LIABILITY
        ))
        
        # Equity accounts
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_RETAINED_EARNINGS, "Retained Earnings", AccountType.EQUITY
        ))
        
        # Revenue accounts
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_MINT_FEE_REVENUE, "Mint Fee Revenue", AccountType.REVENUE
        ))
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_BURN_FEE_REVENUE, "Burn Fee Revenue", AccountType.REVENUE
        ))
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_BRIDGE_FEE_REVENUE, "Bridge Fee Revenue", AccountType.REVENUE
        ))
        
        # Expense accounts
        accounts.append(await self.get_or_create_account(
            self.ACCOUNT_OPERATIONAL_EXPENSE, "Operational Expenses", AccountType.EXPENSE
        ))
        
        await self.session.commit()
        return accounts

    # ============================================================
    # Journal Entry Operations
    # ============================================================

    async def create_journal_entry(
        self,
        entry_date: date,
        description: str,
        reference_type: str,
        reference_id: str,
        lines: List[dict],  # [{"account_code": str, "debit": int, "credit": int, "description": str}]
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Create a journal entry with lines (must balance: sum debit = sum credit)"""
        
        # Validate lines balance
        total_debit = sum(line.get("debit", 0) for line in lines)
        total_credit = sum(line.get("credit", 0) for line in lines)
        
        if total_debit != total_credit:
            raise ValueError(f"Journal entry unbalanced: debits={total_debit}, credits={total_credit}")
        
        # Get previous entry hash for chain integrity
        prev_stmt = select(JournalEntry).where(
            JournalEntry.status == EntryStatus.POSTED
        ).order_by(desc(JournalEntry.entry_number)).limit(1)
        prev_result = await self.session.execute(prev_stmt)
        prev_entry = prev_result.scalar_one_or_none()
        prev_hash = prev_entry.get_hash() if prev_entry else "0" * 64
        
        # Get next entry number
        next_num_stmt = select(func.coalesce(func.max(JournalEntry.entry_number), 0) + 1)
        next_num_result = await self.session.execute(next_num_stmt)
        entry_number = next_num_result.scalar_one()
        
        # Create journal entry
        entry = JournalEntry(
            entry_number=entry_number,
            entry_date=entry_date,
            description=description,
            reference_type=reference_type,
            reference_id=reference_id,
            status=EntryStatus.DRAFT,
            created_by=created_by,
            prev_hash=prev_hash
        )
        self.session.add(entry)
        await self.session.flush()
        
        # Create journal lines
        for i, line_data in enumerate(lines, 1):
            account_stmt = select(Account).where(Account.code == line_data["account_code"])
            account_result = await self.session.execute(account_stmt)
            account = account_result.scalar_one_or_none()
            
            if not account:
                raise ValueError(f"Account not found: {line_data['account_code']}")
            
            line = JournalLine(
                journal_entry_id=entry.id,
                account_id=account.id,
                debit=line_data.get("debit", 0),
                credit=line_data.get("credit", 0),
                description=line_data.get("description", ""),
                line_number=i
            )
            self.session.add(line)
        
        await self.session.flush()
        return entry

    async def post_journal_entry(self, entry_id: UUID, posted_by: UUID) -> JournalEntry:
        """Post a draft journal entry (validates balance, computes hash chain)"""
        stmt = select(JournalEntry).options(selectinload(JournalEntry.lines)).where(
            JournalEntry.id == entry_id
        )
        result = await self.session.execute(stmt)
        entry = result.scalar_one_or_none()
        
        if not entry:
            raise ValueError(f"Journal entry not found: {entry_id}")
        
        if entry.status != EntryStatus.DRAFT:
            raise ValueError(f"Entry already {entry.status.value}")
        
        # Validate balance
        total_debit = sum(line.debit for line in entry.lines)
        total_credit = sum(line.credit for line in entry.lines)
        
        if total_debit != total_credit:
            raise ValueError(f"Entry {entry_id} unbalanced: debits={total_debit}, credits={total_credit}")
        
        # Update status and compute hash
        entry.status = EntryStatus.POSTED
        entry.posted_at = datetime.now(timezone.utc).replace(tzinfo=None)
        entry.posted_by = posted_by
        
        # Compute hash chain: hash(prev_hash || entry_data)
        prev_hash = entry.prev_hash or "0" * 64
        entry_data = f"{entry.entry_number}|{entry.entry_date}|{entry.description}|{entry.reference_type}|{entry.reference_id}|{total_debit}|{total_credit}|{prev_hash}"
        entry.prev_hash = hashlib.sha256(entry_data.encode()).hexdigest()
        
        await self.session.commit()
        return entry

    async def reverse_journal_entry(
        self, entry_id: UUID, reversed_by: UUID, reason: str
    ) -> JournalEntry:
        """Reverse a posted journal entry by creating reversing entry"""
        stmt = select(JournalEntry).options(selectinload(JournalEntry.lines)).where(
            JournalEntry.id == entry_id
        )
        result = await self.session.execute(stmt)
        original = result.scalar_one_or_none()
        
        if not original:
            raise ValueError(f"Journal entry not found: {entry_id}")
        
        if original.status != EntryStatus.POSTED:
            raise ValueError(f"Can only reverse posted entries (status: {original.status.value})")
        
        # Create reversing lines (swap debit/credit)
        reversing_lines = []
        for line in original.lines:
            reversing_lines.append({
                "account_code": line.account.code,
                "debit": line.credit,
                "credit": line.debit,
                "description": f"Reversal: {line.description or original.description}"
            })
        
        # Create reversing entry
        reversing_entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Reversal of entry {original.entry_number}: {reason}",
            reference_type="REVERSAL",
            reference_id=str(original.id),
            lines=reversing_lines,
            created_by=reversed_by
        )
        
        # Post the reversing entry
        await self.post_journal_entry(reversing_entry.id, reversed_by)
        
        # Update original entry
        original.status = EntryStatus.REVERSED
        original.reversed_at = datetime.now(timezone.utc).replace(tzinfo=None)
        original.reversed_by = reversed_by
        original.reversal_reason = reason
        
        await self.session.commit()
        return reversing_entry

    def _compute_entry_hash(self, entry: JournalEntry) -> str:
        """Compute hash for journal entry"""
        total_debit = sum(line.debit for line in entry.lines)
        total_credit = sum(line.credit for line in entry.lines)
        data = f"{entry.entry_number}|{entry.entry_date}|{entry.description}|{entry.reference_type}|{entry.reference_id}|{total_debit}|{total_credit}|{entry.prev_hash}"
        return hashlib.sha256(data.encode()).hexdigest()

    # ============================================================
    # Convenience Methods for IDRC Operations
    # ============================================================

    async def record_mint(
        self,
        amount_wei: int,
        tx_hash: str,
        deposit_reference: str,
        fee_wei: int = 0,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record token minting: Dr Bank Reserve / Cr Token Liability (+ Fee Revenue)"""
        lines = [
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Mint deposit received (ref: {deposit_reference})"
            },
            {
                "account_code": self.ACCOUNT_TOKEN_LIABILITY,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Token liability increase (mint {amount_wei} wei)"
            }
        ]
        
        if fee_wei > 0:
            lines.append({
                "account_code": self.ACCOUNT_MINT_FEE_REVENUE,
                "debit": 0,
                "credit": fee_wei,
                "description": f"Mint fee revenue ({fee_wei} wei)"
            })
            # Fee comes from operational cash
            lines.append({
                "account_code": self.ACCOUNT_OPERATIONAL_CASH,
                "debit": fee_wei,
                "credit": 0,
                "description": "Fee collected from operational cash"
            })
        
        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Token mint: {amount_wei} wei (tx: {tx_hash})",
            reference_type="MINT",
            reference_id=tx_hash,
            lines=lines,
            created_by=created_by
        )
        
        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_burn(
        self,
        amount_wei: int,
        tx_hash: str,
        payout_reference: Optional[str] = None,
        fee_wei: int = 0,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record token burning: Dr Token Liability / Cr Bank Reserve (+ Fee Revenue)"""
        lines = [
            {
                "account_code": self.ACCOUNT_TOKEN_LIABILITY,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Token liability decrease (burn {amount_wei} wei)"
            },
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": 0,
                "credit": amount_wei,
                "description": "Bank reserve for redemption payout"
            }
        ]
        
        if fee_wei > 0:
            lines.append({
                "account_code": self.ACCOUNT_BURN_FEE_REVENUE,
                "debit": 0,
                "credit": fee_wei,
                "description": f"Burn fee revenue ({fee_wei} wei)"
            })
            lines.append({
                "account_code": self.ACCOUNT_OPERATIONAL_CASH,
                "debit": fee_wei,
                "credit": 0,
                "description": "Fee collected from operational cash"
            })
        
        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Token burn: {amount_wei} wei (tx: {tx_hash})",
            reference_type="BURN",
            reference_id=tx_hash,
            lines=lines,
            created_by=created_by
        )
        
        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_bridge_lock(
        self,
        amount_wei: int,
        bridge_nonce: int,
        tx_hash: str,
        src_chain: int,
        dst_chain: int,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record bridge lock (burn on source): Dr Token Liability / Cr Bridge Locked Reserve"""
        lines = [
            {
                "account_code": self.ACCOUNT_TOKEN_LIABILITY,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Bridge lock: token liability decrease (nonce {bridge_nonce})"
            },
            {
                "account_code": self.ACCOUNT_CUSTOMER_LIABILITY_RESERVE,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Bridge locked reserve (src: {src_chain}, dst: {dst_chain})"
            }
        ]
        
        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Bridge lock: {amount_wei} wei (nonce: {bridge_nonce}, src: {src_chain})",
            reference_type="BRIDGE_LOCK",
            reference_id=f"{bridge_nonce}:{tx_hash}",
            lines=lines,
            created_by=created_by
        )
        
        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_bridge_release(
        self,
        amount_wei: int,
        bridge_nonce: int,
        tx_hash: str,
        src_chain: int,
        dst_chain: int,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record bridge release (mint on destination): Dr Bridge Locked Reserve / Cr Token Liability"""
        lines = [
            {
                "account_code": self.ACCOUNT_CUSTOMER_LIABILITY_RESERVE,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Bridge release: locked reserve decrease (nonce {bridge_nonce})"
            },
            {
                "account_code": self.ACCOUNT_TOKEN_LIABILITY,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Bridge release: token liability increase (dst: {dst_chain})"
            }
        ]
        
        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Bridge release: {amount_wei} wei (nonce: {bridge_nonce}, dst: {dst_chain})",
            reference_type="BRIDGE_RELEASE",
            reference_id=f"{bridge_nonce}:{tx_hash}",
            lines=lines,
            created_by=created_by
        )
        
        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_deposit_received(
        self,
        amount_wei: int,
        deposit_id: str,
        user_id: UUID,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record fiat deposit received: Dr Pending Deposits / Cr Bank Reserve"""
        lines = [
            {
                "account_code": self.ACCOUNT_PENDING_DEPOSITS,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Deposit received from user {user_id}"
            },
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Bank reserve increase from deposit {deposit_id}"
            }
        ]
        
        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Deposit received: {amount_wei} wei (deposit: {deposit_id})",
            reference_type="DEPOSIT",
            reference_id=deposit_id,
            lines=lines,
            created_by=created_by
        )
        
        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_payout_initiated(
        self,
        amount_wei: int,
        redemption_id: str,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record payout initiation: Dr Bank Reserve / Cr Pending Withdrawals"""
        lines = [
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Bank reserve for payout {redemption_id}"
            },
            {
                "account_code": self.ACCOUNT_PENDING_WITHDRAWALS,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Payout pending for redemption {redemption_id}"
            }
        ]
        
        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Payout initiated: {amount_wei} wei (redemption: {redemption_id})",
            reference_type="PAYOUT_INIT",
            reference_id=redemption_id,
            lines=lines,
            created_by=created_by
        )
        
        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_payout_completed(
        self,
        amount_wei: int,
        redemption_id: str,
        bank_reference: str,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record payout completion: Dr Pending Withdrawals / Cr Bank Reserve"""
        lines = [
            {
                "account_code": self.ACCOUNT_PENDING_WITHDRAWALS,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Payout completed for redemption {redemption_id}"
            },
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Bank reserve decrease for payout {bank_reference}"
            }
        ]
        
        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Payout completed: {amount_wei} wei (redemption: {redemption_id}, bank: {bank_reference})",
            reference_type="PAYOUT_COMPLETE",
            reference_id=redemption_id,
            lines=lines,
            created_by=created_by
        )
        
        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_blacklist(
        self,
        amount_wei: int,
        address: str,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record blacklist: Dr Token Liability / Cr Encumbered Reserve"""
        lines = [
            {
                "account_code": self.ACCOUNT_TOKEN_LIABILITY,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Blacklist: token liability decrease for {address}"
            },
            {
                "account_code": self.ACCOUNT_ENCUMBERED_RESERVE,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Encumbered reserve for blacklisted address {address}"
            }
        ]
        
        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Address blacklisted: {address} ({amount_wei} wei encumbered)",
            reference_type="BLACKLIST",
            reference_id=address,
            lines=lines,
            created_by=created_by
        )
        
        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_unblacklist(
        self,
        amount_wei: int,
        address: str,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record unblacklist: Dr Encumbered Reserve / Cr Token Liability"""
        lines = [
            {
                "account_code": self.ACCOUNT_ENCUMBERED_RESERVE,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Unblacklist: encumbered reserve release for {address}"
            },
            {
                "account_code": self.ACCOUNT_TOKEN_LIABILITY,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Unblacklist: token liability restored for {address}"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Address unblacklisted: {address} ({amount_wei} wei restored)",
            reference_type="UNBLACKLIST",
            reference_id=address,
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    # ============================================================
    # Redemption Recording (Phase 3 - Redemption Protocol)
    # ============================================================

    async def record_redemption_requested(
        self,
        amount_wei: int,
        redemption_id: str,
        user_address: str,
        fee_wei: int = 0,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record redemption request: Dr Token Liability / Cr Pending Withdrawals (+ Fee Revenue)"""
        net_amount = amount_wei - fee_wei

        lines = [
            {
                "account_code": self.ACCOUNT_TOKEN_LIABILITY,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Redemption requested: token liability decrease (redemption: {redemption_id})"
            },
            {
                "account_code": self.ACCOUNT_PENDING_WITHDRAWALS,
                "debit": 0,
                "credit": net_amount,
                "description": f"Pending withdrawal for redemption {redemption_id}"
            }
        ]

        if fee_wei > 0:
            lines.append({
                "account_code": self.ACCOUNT_BURN_FEE_REVENUE,
                "debit": 0,
                "credit": fee_wei,
                "description": f"Redemption fee revenue ({fee_wei} wei)"
            })
            lines.append({
                "account_code": self.ACCOUNT_OPERATIONAL_CASH,
                "debit": fee_wei,
                "credit": 0,
                "description": "Fee collected from operational cash"
            })

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Redemption requested: {amount_wei} wei (redemption: {redemption_id}, user: {user_address})",
            reference_type="REDEMPTION_REQUEST",
            reference_id=redemption_id,
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_redemption_compliance_approved(
        self,
        amount_wei: int,
        redemption_id: str,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record compliance approval: Dr Pending Withdrawals / Cr Payout Reserve"""
        # Reclassify pending withdrawal to payout-ready reserve
        lines = [
            {
                "account_code": self.ACCOUNT_PENDING_WITHDRAWALS,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Compliance approved: pending withdrawal reclassified (redemption: {redemption_id})"
            },
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Bank reserve allocated for payout (redemption: {redemption_id})"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Redemption compliance approved: {amount_wei} wei (redemption: {redemption_id})",
            reference_type="REDEMPTION_APPROVED",
            reference_id=redemption_id,
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_redemption_compliance_rejected(
        self,
        amount_wei: int,
        redemption_id: str,
        reason: str,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record compliance rejection: Dr Pending Withdrawals / Cr Token Liability (refund)"""
        lines = [
            {
                "account_code": self.ACCOUNT_PENDING_WITHDRAWALS,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Compliance rejected: pending withdrawal reversed (redemption: {redemption_id})"
            },
            {
                "account_code": self.ACCOUNT_TOKEN_LIABILITY,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Token liability restored (redemption: {redemption_id})"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Redemption compliance rejected: {amount_wei} wei (redemption: {redemption_id}, reason: {reason})",
            reference_type="REDEMPTION_REJECTED",
            reference_id=redemption_id,
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_payout_initiated(
        self,
        amount_wei: int,
        redemption_id: str,
        bank_reference: str,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record payout initiation: Dr Bank Reserve / Cr Payout In-Transit"""
        lines = [
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Payout initiated: bank reserve for transfer {bank_reference}"
            },
            {
                "account_code": self.ACCOUNT_PENDING_WITHDRAWALS,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Payout in-transit for redemption {redemption_id}"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Payout initiated: {amount_wei} wei (redemption: {redemption_id}, bank ref: {bank_reference})",
            reference_type="PAYOUT_INITIATED",
            reference_id=redemption_id,
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_payout_completed(
        self,
        amount_wei: int,
        redemption_id: str,
        bank_reference: str,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record payout completion: Dr Payout In-Transit / Cr Bank Reserve"""
        lines = [
            {
                "account_code": self.ACCOUNT_PENDING_WITHDRAWALS,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Payout completed for redemption {redemption_id}"
            },
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Bank reserve decrease for payout {bank_reference}"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Payout completed: {amount_wei} wei (redemption: {redemption_id}, bank: {bank_reference})",
            reference_type="PAYOUT_COMPLETED",
            reference_id=redemption_id,
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_payout_failed(
        self,
        amount_wei: int,
        redemption_id: str,
        reason: str,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record payout failure: Dr Payout In-Transit / Cr Bank Reserve (return to reserve)"""
        lines = [
            {
                "account_code": self.ACCOUNT_PENDING_WITHDRAWALS,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Payout failed: in-transit reversed (redemption: {redemption_id})"
            },
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Bank reserve restored after failed payout {reason}"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Payout failed: {amount_wei} wei (redemption: {redemption_id}, reason: {reason})",
            reference_type="PAYOUT_FAILED",
            reference_id=redemption_id,
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_redemption_refunded(
        self,
        amount_wei: int,
        redemption_id: str,
        refund_tx_hash: str,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record redemption refund: Dr Bank Reserve / Cr Token Liability (mint refund)"""
        lines = [
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Refund: bank reserve for mint {refund_tx_hash}"
            },
            {
                "account_code": self.ACCOUNT_TOKEN_LIABILITY,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Refund: token liability increase (mint refund for redemption {redemption_id})"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Redemption refunded: {amount_wei} wei (redemption: {redemption_id}, tx: {refund_tx_hash})",
            reference_type="REDEMPTION_REFUNDED",
            reference_id=redemption_id,
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    # ============================================================
    # Balance Queries
    # ============================================================

    async def get_account_balance(self, account_code: str) -> Tuple[int, int]:
        """Get total debit and credit for an account from posted entries"""
        stmt = select(
            func.coalesce(func.sum(JournalLine.debit), 0),
            func.coalesce(func.sum(JournalLine.credit), 0)
        ).select_from(JournalLine).join(JournalEntry).join(Account).where(
            and_(
                Account.code == account_code,
                JournalEntry.status == EntryStatus.POSTED
            )
        )
        result = await self.session.execute(stmt)
        debit, credit = result.one()
        return int(debit), int(credit)

    async def get_account_net_balance(self, account_code: str) -> int:
        """Get net balance (debit - credit) for an account"""
        debit, credit = await self.get_account_balance(account_code)
        return debit - credit

    async def get_token_liability(self) -> int:
        """Get total token liability (should match on-chain totalSupply)"""
        return await self.get_account_net_balance(self.ACCOUNT_TOKEN_LIABILITY)

    async def get_bank_reserve(self) -> int:
        """Get total bank reserve"""
        return await self.get_account_net_balance(self.ACCOUNT_BANK_RESERVE)

    async def get_customer_liability_reserve(self) -> int:
        """Get customer liability reserve (bridge locked)"""
        return await self.get_account_net_balance(self.ACCOUNT_CUSTOMER_LIABILITY_RESERVE)

    async def get_operational_cash(self) -> int:
        """Get operational cash"""
        return await self.get_account_net_balance(self.ACCOUNT_OPERATIONAL_CASH)

    async def get_fee_revenue(self) -> int:
        """Get total fee revenue"""
        mint_fee = await self.get_account_net_balance(self.ACCOUNT_MINT_FEE_REVENUE)
        burn_fee = await self.get_account_net_balance(self.ACCOUNT_BURN_FEE_REVENUE)
        bridge_fee = await self.get_account_net_balance(self.ACCOUNT_BRIDGE_FEE_REVENUE)
        return mint_fee + burn_fee + bridge_fee

    async def get_pending_deposits(self) -> int:
        """Get pending deposits"""
        return await self.get_account_net_balance(self.ACCOUNT_PENDING_DEPOSITS)

    async def get_pending_withdrawals(self) -> int:
        """Get pending withdrawals"""
        return await self.get_account_net_balance(self.ACCOUNT_PENDING_WITHDRAWALS)

    async def get_encumbered_reserve(self) -> int:
        """Get encumbered reserve (blacklisted, sanctions)"""
        return await self.get_account_net_balance(self.ACCOUNT_ENCUMBERED_RESERVE)

    # ============================================================
    # On-Chain Data Integration
    # ============================================================

    async def _get_blockchain_manager(self):
        """Get blockchain manager for on-chain queries"""
        return await get_blockchain_manager(Environment.DEVELOPMENT)

    async def _get_event_indexer(self):
        """Get event indexer for historical data"""
        return await get_event_indexer(Environment.DEVELOPMENT)

    async def get_onchain_total_supply(self, chain_id: int = 1) -> int:
        """Get total supply from on-chain token contract"""
        try:
            bm = await self._get_blockchain_manager()
            return await bm.call_contract(chain_id, "IDRCToken", "totalSupply")
        except Exception as e:
            logger.warning(f"Failed to get on-chain total supply: {e}")
            return 0

    async def get_onchain_reserve_balance(self, chain_id: int = 1) -> int:
        """Get reserve balance from ProofOfReserve contract"""
        try:
            bm = await self._get_blockchain_manager()
            return await bm.call_contract(chain_id, "ProofOfReserve", "fiatBalanceIdr")
        except Exception as e:
            logger.warning(f"Failed to get on-chain reserve balance: {e}")
            return 0

    async def get_onchain_collateralization_ratio(self, chain_id: int = 1) -> int:
        """Get collateralization ratio in basis points from ProofOfReserve"""
        try:
            bm = await self._get_blockchain_manager()
            total_supply = await bm.call_contract(chain_id, "IDRCToken", "totalSupply")
            return await bm.call_contract(chain_id, "ProofOfReserve", "reserveRatio", total_supply)
        except Exception as e:
            logger.warning(f"Failed to get on-chain collateralization ratio: {e}")
            return 0

    async def get_latest_oracle_update(self, chain_id: int = 1) -> int:
        """Get timestamp of last oracle update"""
        try:
            bm = await self._get_blockchain_manager()
            return await bm.call_contract(chain_id, "ProofOfReserve", "lastOracleUpdate")
        except Exception as e:
            logger.warning(f"Failed to get last oracle update: {e}")
            return 0

    async def get_latest_audit_proof_hash(self, chain_id: int = 1) -> str:
        """Get latest audit proof hash from ProofOfReserve"""
        try:
            bm = await self._get_blockchain_manager()
            return await bm.call_contract(chain_id, "ProofOfReserve", "latestProofHash")
        except Exception as e:
            logger.warning(f"Failed to get latest audit proof hash: {e}")
            return "0x" + "0" * 64

    # ============================================================
    # Reserve Registry Integration
    # ============================================================

    async def record_reserve_oracle_update(
        self,
        fiat_balance_idr: int,
        submitted_by: str,
        tx_hash: str,
        block_number: int,
        chain_id: int,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record oracle reserve update: Dr Bank Reserve / Cr Customer Liability Reserve"""
        lines = [
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": fiat_balance_idr,
                "credit": 0,
                "description": f"Oracle reserve update from {submitted_by} (block {block_number})"
            },
            {
                "account_code": self.ACCOUNT_CUSTOMER_LIABILITY_RESERVE,
                "debit": 0,
                "credit": fiat_balance_idr,
                "description": f"Customer liability reserve updated to {fiat_balance_idr} wei"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Reserve oracle update: {fiat_balance_idr} wei (tx: {tx_hash})",
            reference_type="RESERVE_ORACLE_UPDATE",
            reference_id=f"{chain_id}:{tx_hash}",
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_audit_proof_submitted(
        self,
        proof_hash: str,
        reported_fiat_idr: int,
        submitted_by: str,
        tx_hash: str,
        chain_id: int,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record audit proof submission"""
        lines = [
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": 0,
                "credit": 0,
                "description": f"Audit proof submitted: {proof_hash}, reported fiat: {reported_fiat_idr}"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Audit proof submitted by {submitted_by} (tx: {tx_hash})",
            reference_type="AUDIT_PROOF",
            reference_id=f"{chain_id}:{tx_hash}",
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def record_reserve_circuit_breaker(
        self,
        staleness_threshold: int,
        last_update: int,
        triggered_by: str,
        tx_hash: str,
        chain_id: int,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """Record circuit breaker trigger"""
        lines = [
            {
                "account_code": self.ACCOUNT_ENCUMBERED_RESERVE,
                "debit": 0,
                "credit": 0,
                "description": f"Circuit breaker triggered: oracle stale > {staleness_threshold}s, last update: {last_update}"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Reserve circuit breaker triggered by {triggered_by} (tx: {tx_hash})",
            reference_type="CIRCUIT_BREAKER",
            reference_id=f"{chain_id}:{tx_hash}",
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    # ============================================================
    # Complete Reconciliation Engine
    # ============================================================

    async def run_daily_reconciliation(self, recon_date: date) -> List[Reconciliation]:
        """Run comprehensive daily reconciliation between on-chain, ledger, and bank"""
        reconciliations = []

        # 1. Supply vs Token Liability (On-chain vs Ledger)
        onchain_supply = await self.get_onchain_total_supply()
        ledger_liability = await self.get_token_liability()

        recon = Reconciliation(
            reconciliation_date=recon_date,
            type="DAILY_SUPPLY",
            expected_value=ledger_liability,
            actual_value=onchain_supply,
            difference=onchain_supply - ledger_liability,
            status="OPEN" if onchain_supply != ledger_liability else "RESOLVED",
            resolved_at=datetime.now(timezone.utc).replace(tzinfo=None) if onchain_supply == ledger_liability else None,
            notes=f"On-chain supply: {onchain_supply}, Ledger liability: {ledger_liability}"
        )
        self.session.add(recon)
        reconciliations.append(recon)

        # 2. Reserve vs Bank (On-chain vs Ledger)
        onchain_reserve = await self.get_onchain_reserve_balance()
        ledger_reserve = await self.get_bank_reserve()

        recon = Reconciliation(
            reconciliation_date=recon_date,
            type="DAILY_RESERVE",
            expected_value=ledger_reserve,
            actual_value=onchain_reserve,
            difference=onchain_reserve - ledger_reserve,
            status="OPEN" if abs(onchain_reserve - ledger_reserve) > 0 else "RESOLVED",
            resolved_at=datetime.now(timezone.utc).replace(tzinfo=None) if onchain_reserve == ledger_reserve else None,
            notes=f"On-chain reserve: {onchain_reserve}, Ledger reserve: {ledger_reserve}"
        )
        self.session.add(recon)
        reconciliations.append(recon)

        # 3. Collateralization Ratio Check
        collateralization_bps = await self.get_onchain_collateralization_ratio()
        is_fully_collateralized = collateralization_bps >= 10000  # 100% = 10000 bps

        recon = Reconciliation(
            reconciliation_date=recon_date,
            type="COLLATERALIZATION",
            expected_value=10000,  # 100% in bps
            actual_value=collateralization_bps,
            difference=collateralization_bps - 10000,
            status="RESOLVED" if is_fully_collateralized else "OPEN",
            resolved_at=datetime.now(timezone.utc).replace(tzinfo=None) if is_fully_collateralized else None,
            notes=f"Collateralization ratio: {collateralization_bps} bps ({collateralization_bps/100:.2f}%)"
        )
        self.session.add(recon)
        reconciliations.append(recon)

        # 4. Deposit-Mint Parity
        deposit_mint_recon = await self._reconcile_deposit_mint_parity(recon_date)
        reconciliations.extend(deposit_mint_recon)

        # 5. Redemption-Burn-Payout Parity
        redemption_recon = await self._reconcile_redemption_burn_payout(recon_date)
        reconciliations.extend(redemption_recon)

        # 6. Bridge Lock-Release Parity
        bridge_recon = await self._reconcile_bridge_lock_release(recon_date)
        reconciliations.extend(bridge_recon)

        # 7. Oracle Attestation Freshness
        oracle_recon = await self._reconcile_oracle_freshness(recon_date)
        reconciliations.extend(oracle_recon)

        await self.session.commit()
        return reconciliations

    async def _reconcile_deposit_mint_parity(self, recon_date: date) -> List[Reconciliation]:
        """Reconcile deposits received with tokens minted"""
        reconciliations = []

        # Query deposit events from indexer
        stmt = select(TokenEvent).where(
            and_(
                TokenEvent.event_type == "MINTED",
                func.date(TokenEvent.timestamp) == recon_date
            )
        )
        result = await self.session.execute(stmt)
        mint_events = result.scalars().all()

        # Query deposit received journal entries
        stmt = select(JournalEntry).where(
            and_(
                JournalEntry.reference_type == "DEPOSIT",
                JournalEntry.entry_date == recon_date,
                JournalEntry.status == EntryStatus.POSTED
            )
        )
        result = await self.session.execute(stmt)
        deposit_entries = result.scalars().all()

        total_minted = sum(event.amount or 0 for event in mint_events)
        total_deposits = 0
        for entry in deposit_entries:
            for line in entry.lines:
                if line.account.code == self.ACCOUNT_PENDING_DEPOSITS:
                    total_deposits += line.debit

        difference = total_minted - total_deposits

        recon = Reconciliation(
            reconciliation_date=recon_date,
            type="DEPOSIT_MINT_PARITY",
            expected_value=total_deposits,
            actual_value=total_minted,
            difference=difference,
            status="OPEN" if difference != 0 else "RESOLVED",
            resolved_at=datetime.now(timezone.utc).replace(tzinfo=None) if difference == 0 else None,
            notes=f"Deposits: {total_deposits}, Minted: {total_minted}, Count: {len(mint_events)} mints, {len(deposit_entries)} deposits"
        )
        self.session.add(recon)
        reconciliations.append(recon)

        return reconciliations

    async def _reconcile_redemption_burn_payout(self, recon_date: date) -> List[Reconciliation]:
        """Reconcile burns, redemptions, and payouts"""
        reconciliations = []

        # Query burn events
        stmt = select(TokenEvent).where(
            and_(
                TokenEvent.event_type == "BURNED",
                func.date(TokenEvent.timestamp) == recon_date
            )
        )
        result = await self.session.execute(stmt)
        burn_events = result.scalars().all()

        # Query payout completed entries
        stmt = select(JournalEntry).where(
            and_(
                JournalEntry.reference_type == "PAYOUT_COMPLETE",
                JournalEntry.entry_date == recon_date,
                JournalEntry.status == EntryStatus.POSTED
            )
        )
        result = await self.session.execute(stmt)
        payout_entries = result.scalars().all()

        total_burned = sum(event.amount or 0 for event in burn_events)
        total_payouts = 0
        for entry in payout_entries:
            for line in entry.lines:
                if line.account.code == self.ACCOUNT_PENDING_WITHDRAWALS:
                    total_payouts += line.debit

        difference = total_burned - total_payouts

        recon = Reconciliation(
            reconciliation_date=recon_date,
            type="REDEMPTION_BURNOUT_PARITY",
            expected_value=total_burned,
            actual_value=total_payouts,
            difference=difference,
            status="OPEN" if difference != 0 else "RESOLVED",
            resolved_at=datetime.now(timezone.utc).replace(tzinfo=None) if difference == 0 else None,
            notes=f"Burned: {total_burned}, Payouts: {total_payouts}, Count: {len(burn_events)} burns, {len(payout_entries)} payouts"
        )
        self.session.add(recon)
        reconciliations.append(recon)

        return reconciliations

    async def _reconcile_bridge_lock_release(self, recon_date: date) -> List[Reconciliation]:
        """Reconcile bridge locks with releases"""
        reconciliations = []

        # Query bridge lock events
        stmt = select(BridgeEvent).where(
            and_(
                BridgeEvent.event_type == "TOKENS_LOCKED",
                func.date(BridgeEvent.timestamp) == recon_date
            )
        )
        result = await self.session.execute(stmt)
        lock_events = result.scalars().all()

        # Query bridge release events
        stmt = select(BridgeEvent).where(
            and_(
                BridgeEvent.event_type == "TOKENS_RELEASED",
                func.date(BridgeEvent.timestamp) == recon_date
            )
        )
        result = await self.session.execute(stmt)
        release_events = result.scalars().all()

        total_locked = sum(event.amount for event in lock_events)
        total_released = sum(event.amount for event in release_events)

        # Check customer liability reserve balance matches locked - released
        liability_reserve = await self.get_customer_liability_reserve()
        expected_reserve = total_locked - total_released

        recon = Reconciliation(
            reconciliation_date=recon_date,
            type="BRIDGE_LOCK_RELEASE_PARITY",
            expected_value=expected_reserve,
            actual_value=liability_reserve,
            difference=liability_reserve - expected_reserve,
            status="OPEN" if liability_reserve != expected_reserve else "RESOLVED",
            resolved_at=datetime.now(timezone.utc).replace(tzinfo=None) if liability_reserve == expected_reserve else None,
            notes=f"Locked: {total_locked}, Released: {total_released}, Reserve: {liability_reserve}"
        )
        self.session.add(recon)
        reconciliations.append(recon)

        return reconciliations

    async def _reconcile_oracle_freshness(self, recon_date: date) -> List[Reconciliation]:
        """Check oracle attestation freshness"""
        reconciliations = []

        last_update = await self.get_latest_oracle_update()
        staleness_threshold = 7200  # 2 hours default

        is_stale = last_update == 0 or (int(datetime.now(timezone.utc).timestamp()) - last_update) > staleness_threshold

        recon = Reconciliation(
            reconciliation_date=recon_date,
            type="ORACLE_FRESHNESS",
            expected_value=staleness_threshold,
            actual_value=int(datetime.now(timezone.utc).timestamp()) - last_update if last_update > 0 else staleness_threshold + 1,
            difference=(int(datetime.now(timezone.utc).timestamp()) - last_update - staleness_threshold) if last_update > 0 else staleness_threshold + 1,
            status="RESOLVED" if not is_stale else "OPEN",
            resolved_at=datetime.now(timezone.utc).replace(tzinfo=None) if not is_stale else None,
            notes=f"Last oracle update: {last_update} ({datetime.fromtimestamp(last_update, tz=timezone.utc) if last_update > 0 else 'never'}), Staleness threshold: {staleness_threshold}s"
        )
        self.session.add(recon)
        reconciliations.append(recon)

        return reconciliations

    # ============================================================
    # Deposit Verification System
    # ============================================================

    async def verify_deposit_evidence(
        self,
        deposit_id: str,
        expected_amount_wei: int,
        expected_beneficiary: str,
        chain_id: int = 1
    ) -> Dict[str, Any]:
        """
        Verify deposit evidence against on-chain state.
        Returns verification result with proof for issuance authorization.
        """
        # Check on-chain deposit events (would integrate with bank API in production)
        # For now, query indexer for deposit-related events
        try:
            bm = await self._get_blockchain_manager()

            # Check if ProofOfReserve has sufficient balance
            onchain_reserve = await bm.call_contract(chain_id, "ProofOfReserve", "fiatBalanceIdr")
            if onchain_reserve < expected_amount_wei:
                return {
                    "verified": False,
                    "reason": f"Insufficient reserve: {onchain_reserve} < {expected_amount_wei}",
                    "onchain_reserve": onchain_reserve,
                    "required": expected_amount_wei
                }

            # Check collateralization
            collateralization = await bm.call_contract(chain_id, "ProofOfReserve", "reserveRatio",
                                                        await bm.call_contract(chain_id, "IDRCToken", "totalSupply") + expected_amount_wei)
            if collateralization < 10000:  # 100%
                return {
                    "verified": False,
                    "reason": f"Would breach collateralization: {collateralization} bps",
                    "collateralization_bps": collateralization
                }

            # Get reserve proof hash for authorization
            proof_hash = await bm.call_contract(chain_id, "ProofOfReserve", "latestProofHash")

            return {
                "verified": True,
                "deposit_id": deposit_id,
                "amount_wei": expected_amount_wei,
                "beneficiary": expected_beneficiary,
                "reserve_proof_hash": proof_hash,
                "onchain_reserve": onchain_reserve,
                "collateralization_bps": collateralization,
                "verified_at": int(datetime.now(timezone.utc).timestamp())
            }

        except Exception as e:
            logger.error(f"Deposit verification failed: {e}")
            return {
                "verified": False,
                "reason": f"Verification error: {str(e)}"
            }

    async def create_issuance_authorization(
        self,
        deposit_id: str,
        beneficiary: str,
        amount_wei: int,
        expiration_hours: int = 24,
        chain_id: int = 1,
        created_by: Optional[UUID] = None
    ) -> Optional[JournalEntry]:
        """
        Create deposit-backed issuance authorization (mirrors on-chain authorizeIssuance).
        This should be called after verify_deposit_evidence returns success.
        """
        verification = await self.verify_deposit_evidence(deposit_id, amount_wei, beneficiary, chain_id)

        if not verification["verified"]:
            logger.error(f"Cannot create authorization: {verification['reason']}")
            return None

        # Record the authorization in ledger
        lines = [
            {
                "account_code": self.ACCOUNT_PENDING_DEPOSITS,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Issuance authorized for deposit {deposit_id} -> {beneficiary}"
            },
            {
                "account_code": self.ACCOUNT_TOKEN_LIABILITY,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Authorized token liability for {beneficiary}"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Issuance authorization: {amount_wei} wei for deposit {deposit_id} (beneficiary: {beneficiary})",
            reference_type="ISSUANCE_AUTH",
            reference_id=deposit_id,
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    async def consume_issuance_authorization(
        self,
        deposit_id: str,
        beneficiary: str,
        amount_wei: int,
        tx_hash: str,
        chain_id: int,
        created_by: Optional[UUID] = None
    ) -> JournalEntry:
        """
        Record mint from authorization consumption (mirrors on-chain mintFromAuthorization).
        """
        # Reverse the pending deposit
        lines = [
            {
                "account_code": self.ACCOUNT_PENDING_DEPOSITS,
                "debit": 0,
                "credit": amount_wei,
                "description": f"Authorization consumed for mint: {deposit_id}"
            },
            {
                "account_code": self.ACCOUNT_BANK_RESERVE,
                "debit": amount_wei,
                "credit": 0,
                "description": f"Reserve confirmed for mint {tx_hash}"
            }
        ]

        entry = await self.create_journal_entry(
            entry_date=date.today(),
            description=f"Mint from authorization: {amount_wei} wei (deposit: {deposit_id}, tx: {tx_hash})",
            reference_type="MINT_FROM_AUTH",
            reference_id=f"{deposit_id}:{tx_hash}",
            lines=lines,
            created_by=created_by
        )

        return await self.post_journal_entry(entry.id, created_by) if created_by else entry

    # ============================================================
    # Reserve Registry Queries
    # ============================================================

    async def get_reserve_registry_state(self, chain_id: int = 1) -> Dict[str, Any]:
        """Get complete reserve registry state from on-chain"""
        try:
            bm = await self._get_blockchain_manager()

            # Get all reserve state
            total_supply = await bm.call_contract(chain_id, "IDRCToken", "totalSupply")
            fiat_balance = await bm.call_contract(chain_id, "ProofOfReserve", "fiatBalanceIdr")
            last_update = await bm.call_contract(chain_id, "ProofOfReserve", "lastOracleUpdate")
            collateralization = await bm.call_contract(chain_id, "ProofOfReserve", "reserveRatio", total_supply)
            is_fully_collateralized = await bm.call_contract(chain_id, "ProofOfReserve", "isFullyCollateralised", total_supply)
            oracle_signers = await bm.call_contract(chain_id, "ProofOfReserve", "getOracleSigners")
            required_sigs = await bm.call_contract(chain_id, "ProofOfReserve", "requiredSignatures")
            signer_count = await bm.call_contract(chain_id, "ProofOfReserve", "oracleSignerCount")
            latest_attestation = await bm.call_contract(chain_id, "ProofOfReserve", "latestAttestation")
            latest_proof = await bm.call_contract(chain_id, "ProofOfReserve", "latestProofHash")
            audit_count = await bm.call_contract(chain_id, "ProofOfReserve", "auditReportCount")

            return {
                "chain_id": chain_id,
                "total_supply": total_supply,
                "fiat_balance_idr": fiat_balance,
                "last_oracle_update": last_update,
                "last_oracle_update_iso": datetime.fromtimestamp(last_update, tz=timezone.utc).isoformat() if last_update > 0 else None,
                "collateralization_ratio_bps": collateralization,
                "is_fully_collateralized": is_fully_collateralized,
                "oracle_signers": oracle_signers,
                "required_signatures": required_sigs,
                "oracle_signer_count": signer_count,
                "latest_attestation": latest_attestation,
                "latest_proof_hash": latest_proof,
                "audit_report_count": audit_count,
                "staleness_threshold": 7200,  # From contract constant
                "attestation_validity": 7200,  # From contract constant
            }
        except Exception as e:
            logger.error(f"Failed to get reserve registry state: {e}")
            return {
                "chain_id": chain_id,
                "error": str(e)
            }

    # ============================================================
    # Advanced Financial Reporting
    # ============================================================

    async def create_detailed_snapshot(self, snapshot_date: date, chain_id: int = 1) -> FinancialSnapshot:
        """Create detailed financial snapshot with on-chain data"""
        # Get all balances
        total_fiat_reserve = await self.get_bank_reserve()
        customer_liability_reserve = await self.get_customer_liability_reserve()
        operational_cash = await self.get_operational_cash()
        fee_revenue_reserve = await self.get_fee_revenue()
        pending_deposits = await self.get_pending_deposits()
        encumbered_reserve = await self.get_encumbered_reserve()
        total_token_liability = await self.get_token_liability()
        pending_withdrawals = await self.get_pending_withdrawals()

        # Get on-chain state
        onchain_total_supply = await self.get_onchain_total_supply(chain_id)
        onchain_reserve_balance = await self.get_onchain_reserve_balance(chain_id)
        onchain_collateralization = await self.get_onchain_collateralization_ratio(chain_id)

        # Collateralization ratio in basis points
        collateralization_ratio_bps = None
        if total_token_liability > 0:
            collateralization_ratio_bps = int((total_fiat_reserve * 10000) // total_token_liability)

        # Previous snapshot hash
        prev_stmt = select(FinancialSnapshot).order_by(
            desc(FinancialSnapshot.snapshot_date)
        ).limit(1)
        prev_result = await self.session.execute(prev_stmt)
        prev_snapshot = prev_result.scalar_one_or_none()
        prev_hash = prev_snapshot.snapshot_hash if prev_snapshot else "0" * 64

        # Compute snapshot hash
        snapshot_data = f"{snapshot_date}|{total_fiat_reserve}|{total_token_liability}|{onchain_total_supply}|{onchain_reserve_balance}|{prev_hash}"
        snapshot_hash = hashlib.sha256(snapshot_data.encode()).hexdigest()

        snapshot = FinancialSnapshot(
            snapshot_date=snapshot_date,
            snapshot_type="DAILY",
            total_fiat_reserve=total_fiat_reserve,
            customer_liability_reserve=customer_liability_reserve,
            operational_cash=operational_cash,
            fee_revenue_reserve=fee_revenue_reserve,
            pending_deposits=pending_deposits,
            encumbered_reserve=encumbered_reserve,
            total_token_liability=total_token_liability,
            pending_withdrawals=pending_withdrawals,
            onchain_total_supply=onchain_total_supply,
            onchain_reserve_balance=onchain_reserve_balance,
            collateralization_ratio_bps=collateralization_ratio_bps,
            prev_snapshot_hash=prev_hash,
            snapshot_hash=snapshot_hash
        )

        self.session.add(snapshot)
        await self.session.commit()
        return snapshot

    async def get_financial_health_detailed(self, chain_id: int = 1) -> Dict[str, Any]:
        """Get comprehensive financial health with on-chain verification"""
        # Ledger balances
        total_token_liability = await self.get_token_liability()
        total_fiat_reserve = await self.get_bank_reserve()
        pending_deposits = await self.get_pending_deposits()
        pending_withdrawals = await self.get_pending_withdrawals()
        encumbered_reserve = await self.get_encumbered_reserve()
        fee_revenue = await self.get_fee_revenue()

        # On-chain state
        onchain_supply = await self.get_onchain_total_supply(chain_id)
        onchain_reserve = await self.get_onchain_reserve_balance(chain_id)
        onchain_collateralization = await self.get_onchain_collateralization_ratio(chain_id)
        last_oracle_update = await self.get_latest_oracle_update(chain_id)
        latest_proof = await self.get_latest_audit_proof_hash(chain_id)

        # Calculations
        collateralization_ratio_bps = None
        is_fully_collateralized = False
        if total_token_liability > 0:
            collateralization_ratio_bps = int((total_fiat_reserve * 10000) // total_token_liability)
            is_fully_collateralized = collateralization_ratio_bps >= 10000

        # Reserve registry state
        reserve_state = await self.get_reserve_registry_state(chain_id)

        # Last reconciliation status
        stmt = select(Reconciliation).order_by(desc(Reconciliation.reconciliation_date)).limit(1)
        result = await self.session.execute(stmt)
        last_recon = result.scalar_one_or_none()

        reconciliation_status = {}
        if last_recon:
            stmt = select(Reconciliation).where(Reconciliation.reconciliation_date == last_recon.reconciliation_date)
            result = await self.session.execute(stmt)
            recons = result.scalars().all()
            reconciliation_status = {r.type: r.status for r in recons}

        return {
            "ledger": {
                "total_token_liability": total_token_liability,
                "total_fiat_reserve": total_fiat_reserve,
                "pending_deposits": pending_deposits,
                "pending_withdrawals": pending_withdrawals,
                "encumbered_reserve": encumbered_reserve,
                "fee_revenue": fee_revenue,
                "collateralization_ratio_bps": collateralization_ratio_bps,
                "is_fully_collateralized": is_fully_collateralized,
            },
            "onchain": {
                "total_supply": onchain_supply,
                "reserve_balance": onchain_reserve,
                "collateralization_ratio_bps": onchain_collateralization,
                "last_oracle_update": last_oracle_update,
                "latest_proof_hash": latest_proof,
            },
            "reserve_registry": reserve_state,
            "reconciliation": {
                "last_reconciliation_date": last_recon.reconciliation_date.isoformat() if last_recon else None,
                "status": reconciliation_status,
            },
            "alerts": self._generate_financial_alerts(
                total_token_liability, total_fiat_reserve,
                onchain_supply, onchain_reserve,
                collateralization_ratio_bps, onchain_collateralization,
                last_oracle_update
            )
        }

    def _generate_financial_alerts(
        self,
        ledger_liability: int,
        ledger_reserve: int,
        onchain_supply: int,
        onchain_reserve: int,
        ledger_collat_bps: Optional[int],
        onchain_collat_bps: int,
        last_oracle_update: int
    ) -> List[Dict[str, Any]]:
        """Generate financial alerts based on reconciliation results"""
        alerts = []
        now = int(datetime.now(timezone.utc).timestamp())

        # Supply mismatch
        if ledger_liability != onchain_supply:
            diff = abs(ledger_liability - onchain_supply)
            alerts.append({
                "level": "CRITICAL" if diff > ledger_liability * 0.01 else "WARNING",
                "code": "SUPPLY_MISMATCH",
                "message": f"Ledger liability ({ledger_liability}) != On-chain supply ({onchain_supply}), diff: {diff}",
                "details": {"ledger": ledger_liability, "onchain": onchain_supply, "difference": diff}
            })

        # Reserve mismatch
        if ledger_reserve != onchain_reserve:
            diff = abs(ledger_reserve - onchain_reserve)
            alerts.append({
                "level": "CRITICAL" if diff > ledger_reserve * 0.01 else "WARNING",
                "code": "RESERVE_MISMATCH",
                "message": f"Ledger reserve ({ledger_reserve}) != On-chain reserve ({onchain_reserve}), diff: {diff}",
                "details": {"ledger": ledger_reserve, "onchain": onchain_reserve, "difference": diff}
            })

        # Undercollateralized
        if ledger_collat_bps is not None and ledger_collat_bps < 10000:
            alerts.append({
                "level": "CRITICAL",
                "code": "UNDERCOLLATERALIZED",
                "message": f"Ledger collateralization ratio: {ledger_collat_bps} bps ({ledger_collat_bps/100:.2f}%) < 100%",
                "details": {"collateralization_bps": ledger_collat_bps}
            })

        if onchain_collat_bps < 10000:
            alerts.append({
                "level": "CRITICAL",
                "code": "ONCHAIN_UNDERCOLLATERALIZED",
                "message": f"On-chain collateralization ratio: {onchain_collat_bps} bps ({onchain_collat_bps/100:.2f}%) < 100%",
                "details": {"collateralization_bps": onchain_collat_bps}
            })

        # Stale oracle
        if last_oracle_update == 0 or (now - last_oracle_update) > 7200:
            alerts.append({
                "level": "WARNING" if last_oracle_update > 0 else "CRITICAL",
                "code": "ORACLE_STALE",
                "message": f"Oracle data stale: last update {last_oracle_update} ({datetime.fromtimestamp(last_oracle_update, tz=timezone.utc) if last_oracle_update > 0 else 'never'})",
                "details": {"last_update": last_oracle_update, "age_seconds": now - last_oracle_update if last_oracle_update > 0 else None}
            })

        return alerts

    # ============================================================
    # Financial Snapshots
    # ============================================================

    async def create_daily_snapshot(self, snapshot_date: date) -> FinancialSnapshot:
        """Create daily financial snapshot for audit trail"""
        # Get all balances
        total_fiat_reserve = await self.get_bank_reserve()
        customer_liability_reserve = await self.get_customer_liability_reserve()
        operational_cash = await self.get_operational_cash()
        fee_revenue_reserve = await self.get_fee_revenue()
        pending_deposits = await self.get_pending_deposits()
        encumbered_reserve = await self.get_encumbered_reserve()
        total_token_liability = await self.get_token_liability()
        pending_withdrawals = await self.get_pending_withdrawals()
        
        # On-chain state (placeholder)
        onchain_total_supply = 0
        onchain_reserve_balance = 0
        
        # Collateralization ratio in basis points
        collateralization_ratio_bps = None
        if total_token_liability > 0:
            collateralization_ratio_bps = int((total_fiat_reserve * 10000) // total_token_liability)
        
        # Previous snapshot hash
        prev_stmt = select(FinancialSnapshot).order_by(
            desc(FinancialSnapshot.snapshot_date)
        ).limit(1)
        prev_result = await self.session.execute(prev_stmt)
        prev_snapshot = prev_result.scalar_one_or_none()
        prev_hash = prev_snapshot.snapshot_hash if prev_snapshot else "0" * 64
        
        # Compute snapshot hash
        snapshot_data = f"{snapshot_date}|{total_fiat_reserve}|{total_token_liability}|{prev_hash}"
        snapshot_hash = hashlib.sha256(snapshot_data.encode()).hexdigest()
        
        snapshot = FinancialSnapshot(
            snapshot_date=snapshot_date,
            snapshot_type="DAILY",
            total_fiat_reserve=total_fiat_reserve,
            customer_liability_reserve=customer_liability_reserve,
            operational_cash=operational_cash,
            fee_revenue_reserve=fee_revenue_reserve,
            pending_deposits=pending_deposits,
            encumbered_reserve=encumbered_reserve,
            total_token_liability=total_token_liability,
            pending_withdrawals=pending_withdrawals,
            onchain_total_supply=onchain_total_supply,
            onchain_reserve_balance=onchain_reserve_balance,
            collateralization_ratio_bps=collateralization_ratio_bps,
            prev_snapshot_hash=prev_hash,
            snapshot_hash=snapshot_hash
        )
        
        self.session.add(snapshot)
        await self.session.commit()
        return snapshot


def wei_to_decimal(wei: int) -> Decimal:
    """Convert wei (18 decimals) to Decimal for display"""
    return Decimal(wei) / Decimal(10**18)


def decimal_to_wei(amount: Decimal) -> int:
    """Convert Decimal to wei (18 decimals)"""
    return int((amount * Decimal(10**18)).quantize(Decimal('1')))


# Export for use in other modules
__all__ = [
    "LedgerService",
    "wei_to_decimal",
    "decimal_to_wei",
]
