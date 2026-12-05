"""Pure business rules: advance policy, fee, repayment waterfall, instalments.

No I/O here, so every rule in CLAUDE.md section 4 is unit-testable.
Money is Decimal. Rounding is half-up to 2 decimals, applied at the edges only.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app import config

CENT = Decimal("0.01")
ZERO = Decimal("0")


def money(value) -> Decimal:
    """Round half-up to 2 decimals. Accepts str/int/Decimal; floats go through str() first."""
    if isinstance(value, float):
        value = str(value)
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PolicyDecision:
    decision: str  # AUTO | AUTO_FLAGGED | REVIEW
    advance_share: Decimal
    annual_rate: Decimal | None
    reason: str


def select_policy(p_accept: float | Decimal, anomaly: bool) -> PolicyDecision:
    """Rule 4: map the acceptance probability (and anomaly flag) to an advance policy."""
    if anomaly:
        return PolicyDecision("REVIEW", ZERO, None, "Anomaly detected: held for review")
    p = Decimal(str(p_accept))
    for band in config.ADVANCE_POLICY:
        if p >= band.min_p:
            return PolicyDecision(band.decision, band.advance_share, band.annual_rate, f"p_accept >= {band.min_p}")
    return PolicyDecision("REVIEW", ZERO, None, f"p_accept {p} below the lowest band")


def compute_fee(advance: Decimal, annual_rate: Decimal, expected_days: int) -> Decimal:
    """Rule 5: fee = advance x annual_rate x expected_days / 365, rounded, with a rate cap."""
    if annual_rate > config.MAX_ANNUAL_RATE:
        raise ValueError(f"annual_rate {annual_rate} exceeds MAX_ANNUAL_RATE {config.MAX_ANNUAL_RATE}")
    if expected_days < 0:
        raise ValueError("expected_days must be >= 0")
    return money(Decimal(advance) * Decimal(annual_rate) * Decimal(expected_days) / Decimal(365))


@dataclass(frozen=True)
class Quote:
    total: Decimal
    expected_refund: Decimal
    advance: Decimal
    patient_share: Decimal
    fee: Decimal
    annual_rate: Decimal | None
    expected_days: int
    decision: str
    reason: str

    @property
    def total_to_repay(self) -> Decimal:
        return money(self.advance + self.fee)


def build_quote(
    total: Decimal,
    expected_refund: Decimal,
    p_accept: float,
    expected_days: int,
    anomaly: bool,
    available_credit: Decimal,
) -> Quote:
    """Rule 3: only the insured share is advanced, capped by the credit line."""
    total = money(total)
    expected_refund = money(min(Decimal(expected_refund), total))  # never more than the sale
    policy = select_policy(p_accept, anomaly)
    if policy.decision == "REVIEW" or available_credit <= 0:
        reason = policy.reason if policy.decision == "REVIEW" else "No available credit on the health line"
        return Quote(total, expected_refund, money(ZERO), total, money(ZERO), None, expected_days, "REVIEW", reason)

    advance = money(min(policy.advance_share * expected_refund, Decimal(available_credit)))
    fee = compute_fee(advance, policy.annual_rate, expected_days)
    return Quote(
        total=total,
        expected_refund=expected_refund,
        advance=advance,
        patient_share=money(total - advance),
        fee=fee,
        annual_rate=policy.annual_rate,
        expected_days=expected_days,
        decision=policy.decision,
        reason=policy.reason,
    )


@dataclass(frozen=True)
class Waterfall:
    to_principal: Decimal
    to_fee: Decimal
    to_patient: Decimal
    remaining_principal: Decimal
    remaining_fee: Decimal

    @property
    def to_cih(self) -> Decimal:
        return money(self.to_principal + self.to_fee)

    @property
    def remaining(self) -> Decimal:
        return money(self.remaining_principal + self.remaining_fee)


def repayment_waterfall(refund: Decimal, principal_due: Decimal, fee_due: Decimal) -> Waterfall:
    """Rule 6: principal first, then fee, remainder back to the patient."""
    refund = money(refund)
    to_principal = min(refund, principal_due)
    left = refund - to_principal
    to_fee = min(left, fee_due)
    left -= to_fee
    return Waterfall(
        to_principal=money(to_principal),
        to_fee=money(to_fee),
        to_patient=money(left),
        remaining_principal=money(principal_due - to_principal),
        remaining_fee=money(fee_due - to_fee),
    )


def instalment_schedule(amount_due: Decimal, months: int = config.INSTALMENT_MONTHS) -> list[Decimal]:
    """Rule 7: equal instalments, the last one absorbs the rounding. No penalty fees."""
    amount_due = money(amount_due)
    if amount_due <= 0:
        return []
    base = money(amount_due / months)
    parts = [base] * (months - 1)
    parts.append(money(amount_due - base * (months - 1)))
    return parts


def expected_loss(p_accept: float, principal: Decimal, recovery_rate: Decimal = config.RECOVERY_RATE) -> Decimal:
    """Section 8: (1 - p_accept) x (1 - recovery_rate) x principal."""
    p = Decimal(str(p_accept))
    return money((Decimal(1) - p) * (Decimal(1) - recovery_rate) * Decimal(principal))

