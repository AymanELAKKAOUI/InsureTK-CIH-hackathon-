"""SQLModel tables (SQLite). Our ledger is the source of truth; mock IDs are stored alongside ours.

Data minimisation (rule 8): we store a drug class code, never a medicine name or diagnosis.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import String, TypeDecorator
from sqlmodel import JSON, Column, Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DecimalStr(TypeDecorator):
    """Stores Decimal as TEXT so SQLite never turns money into floats."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else str(Decimal(value))

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)


def money_field(default: str = "0") -> Decimal:
    return Field(default=Decimal(default).quantize(Decimal("0.01")), sa_type=DecimalStr)


class Patient(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    phone: str = Field(index=True)
    first_name: str = ""
    wallet_contract_id: Optional[str] = None
    wallet_rib: Optional[str] = None
    consent_id: Optional[str] = None  # BaaS CreateConsent id (cns_...)
    baas_subject_id: Optional[str] = None
    insurer: str = "CNSS"
    # Eligibility: verified once at onboarding with the insurer. We keep the member reference (needed to
    # file claims) but never the CIN or birth date, which are only passed through for the check (rule 8).
    insurer_member_ref: Optional[str] = None
    eligibility: str = "PENDING"  # PENDING | VERIFIED | NOT_PARTNER | NOT_MEMBER | IDENTITY_MISMATCH | RIGHTS_CLOSED
    eligibility_checked_at: Optional[datetime] = None
    deleted: bool = False
    created_at: datetime = Field(default_factory=utcnow)


class CreditLine(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    patient_id: int = Field(foreign_key="patient.id", index=True)
    limit: Decimal = money_field("2000")
    used: Decimal = money_field("0")
    status: str = "OFFERED"  # OFFERED | ACTIVE | SUSPENDED
    lender: str = "CIH"
    offered_at: datetime = Field(default_factory=utcnow)
    activated_at: Optional[datetime] = None


class Pharmacy(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    city: str = ""
    baas_onboarding_id: Optional[str] = None
    baas_account_id: Optional[str] = None
    baas_merchant_id: Optional[str] = None
    merchant_contract_id: Optional[str] = None
    merchant_phone: str = ""
    created_at: datetime = Field(default_factory=utcnow)


class Sale(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    pharmacy_id: int = Field(foreign_key="pharmacy.id", index=True)
    patient_id: int = Field(foreign_key="patient.id", index=True)
    total: Decimal = money_field()
    patient_share: Decimal = money_field()
    drug_class: str
    docs_complete: bool = True
    prescription_days: int = 2  # age of the prescription at sale time (sent to the insurer as a date)
    status: str = "QUOTED"  # QUOTED | PAID | REVIEW | CANCELLED
    qr_token: Optional[str] = None
    patient_payment_ref: Optional[str] = None  # wallet referenceId of the patient's share
    paid: bool = False
    seeded: bool = False  # synthetic history created by /demo/reset
    created_at: datetime = Field(default_factory=utcnow)


class Advance(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    sale_id: int = Field(foreign_key="sale.id", index=True)
    lender: str = "CIH"
    principal: Decimal = money_field()
    fee: Decimal = money_field()
    annual_rate: Optional[Decimal] = Field(default=None, sa_type=DecimalStr)
    expected_days: int = 15
    expected_refund: Decimal = money_field()
    model_expected_refund: Optional[Decimal] = Field(default=None, sa_type=DecimalStr)
    p_accept: float = 0.0
    anomaly: bool = False
    decision: str = "AUTO"  # AUTO | AUTO_FLAGGED | REVIEW
    reasons: list = Field(default_factory=list, sa_column=Column(JSON))
    status: str = "QUOTED"  # QUOTED|DISBURSED|CLAIM_SUBMITTED|REPAID|IN_INSTALMENTS|DEFAULTED|REVIEW
    cnss_claim_number: Optional[str] = None
    claim_decision: Optional[str] = None
    claim_reason: Optional[str] = None  # insurer reason code (e.g. DROITS_FERMES), no medical detail
    refund_amount: Optional[Decimal] = Field(default=None, sa_type=DecimalStr)
    disbursement_ref: Optional[str] = None  # wallet MerchantCashIn transactionReference
    repaid_principal: Decimal = money_field()
    repaid_fee: Decimal = money_field()
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Repayment(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    advance_id: int = Field(foreign_key="advance.id", index=True)
    amount: Decimal = money_field()
    to_principal: Decimal = money_field()
    to_fee: Decimal = money_field()
    source: str = "REFUND"  # REFUND | INSTALMENT
    wallet_ref: Optional[str] = None
    at: datetime = Field(default_factory=utcnow)


class Instalment(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    advance_id: int = Field(foreign_key="advance.id", index=True)
    seq: int
    amount: Decimal = money_field()
    due_at: datetime
    status: str = "PENDING"  # PENDING | PAID | MISSED
    paid_at: Optional[datetime] = None
    wallet_ref: Optional[str] = None


class AuditEvent(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    at: datetime = Field(default_factory=utcnow)
    actor: str
    action: str
    ref: str = ""
    detail: dict = Field(default_factory=dict, sa_column=Column(JSON))


class WebhookEvent(SQLModel, table=True):
    id: str = Field(primary_key=True)  # event id, used for deduplication
    source: str = "CIH"
    type: str = ""
    received_at: datetime = Field(default_factory=utcnow)
    processed: bool = False
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))


class WebhookSubscription(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    pharmacy_id: Optional[int] = None
    subscription_id: str
    signing_secret: str
    events: list = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)


class InvoiceAdvance(SQLModel, table=True):
    """Story D: pharmacy mode (tiers payant), invoice advance financed by CIH through BaaS."""

    id: Optional[int] = Field(default=None, primary_key=True)
    pharmacy_id: int = Field(foreign_key="pharmacy.id")
    insurer: str = "CNSS"
    invoice_id: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_amount: Decimal = money_field()
    eligibility_id: Optional[str] = None
    financing_id: Optional[str] = None
    advanced_amount: Decimal = money_field()
    fees: Decimal = money_field()
    status: str = "REQUESTED"
    created_at: datetime = Field(default_factory=utcnow)


class KV(SQLModel, table=True):
    """Small key/value store for demo settings (clock offset, Prefer scenario)."""

    key: str = Field(primary_key=True)
    value: str = ""
