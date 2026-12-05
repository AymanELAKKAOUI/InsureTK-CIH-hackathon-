"""All tunable business rules and environment settings live here (CLAUDE.md section 4).

Numbers are demo / placeholder values. MAX_ANNUAL_RATE in particular must be checked
with CIH: Bank Al-Maghrib sets the real maximum rate.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", extra="ignore")

    database_url: str = f"sqlite:///{(ROOT_DIR / 'insuretk.db').as_posix()}"
    backend_public_url: str = "http://127.0.0.1:8000"
    frontend_origin: str = "http://localhost:5173"
    demo_mode: bool = True
    demo_skip_offer_period: bool = True

    baas_base_url: str = "http://127.0.0.1:4010"
    baas_token_url: str = "http://127.0.0.1:4010/invoke/pub.apigateway.oauth2/getAccessToken"
    baas_client_id: str = "sandbox-client"
    baas_client_secret: str = "sandbox-secret"
    baas_offline_fallback: bool = True

    wallet_base_url: str = "http://127.0.0.1:4020"
    wallet_token_url: str = "http://127.0.0.1:4020/invoke/pub.apigateway.oauth2/getAccessToken"
    wallet_client_id: str = "sandbox-client"
    wallet_client_secret: str = "sandbox-secret"

    cnss_base_url: str = "http://127.0.0.1:4030"
    cnss_callback_url: str = "http://127.0.0.1:8000/webhooks/cnss"

    cih_webhook_secret: str = "whsec_sandbox_9f2c4e7a1b"
    webhook_tolerance_seconds: int = 300

    cih_collection_phone: str = "212600000001"
    cih_disbursement_phone: str = "212600000002"


settings = Settings()

# ---------------------------------------------------------------------------
# Business rules (section 4). Money is Decimal everywhere.
# ---------------------------------------------------------------------------
LENDER = "CIH"  # Rule 1: CIH is the lender. InsureTK never lends or holds funds.

CREDIT_LINE_LIMIT = Decimal("2000")  # Rule 2: default health credit line, MAD
OFFER_VALIDITY_DAYS = 7  # Law 31-08: written prior offer valid 7 days

MAX_ANNUAL_RATE = Decimal("0.14")  # Rule 5: PLACEHOLDER cap, check with CIH / Bank Al-Maghrib
INSTALMENT_MONTHS = 3  # Rule 7
INSTALMENT_PERIOD_DAYS = 30
RECOVERY_RATE = Decimal("0.8")  # Assumption for expected loss display (section 8)
DEFAULT_EXPECTED_DAYS = 15  # Used only if the model is unavailable


@dataclass(frozen=True)
class PolicyBand:
    min_p: Decimal  # inclusive lower bound on p_accept
    advance_share: Decimal
    annual_rate: Decimal
    decision: str  # AUTO | AUTO_FLAGGED


# Rule 4: advance policy by score, evaluated top to bottom. Below the last band -> REVIEW.
ADVANCE_POLICY: tuple[PolicyBand, ...] = (
    PolicyBand(Decimal("0.90"), Decimal("0.90"), Decimal("0.09"), "AUTO"),
    PolicyBand(Decimal("0.75"), Decimal("0.80"), Decimal("0.12"), "AUTO"),
    PolicyBand(Decimal("0.60"), Decimal("0.60"), Decimal("0.14"), "AUTO_FLAGGED"),
)

# Anomaly rule (section 8): >= N prior purchases of the same high-price class within the window.
ANOMALY_WINDOW_DAYS = 7
ANOMALY_MAX_PRIOR_PURCHASES = 3

# Rule 8: we only ever store a drug class code, never a medicine name or diagnosis.
# refund_rate is the mock insurer's synthetic tariff (share of the price refunded), NOT a real AMO tariff.
DRUG_CLASSES: dict[str, dict] = {
    "CARDIO_CHRONIC": {"label": "Cardiovascular (chronic)", "chronic": True, "high_price": False, "refund_rate": "0.70"},
    "DIABETES_ORAL": {"label": "Diabetes, oral", "chronic": True, "high_price": False, "refund_rate": "0.70"},
    "INSULIN": {"label": "Insulin", "chronic": True, "high_price": False, "refund_rate": "0.80"},
    "RESPIRATORY_CHRONIC": {"label": "Respiratory (chronic)", "chronic": True, "high_price": False, "refund_rate": "0.70"},
    "PSYCHIATRY": {"label": "Psychiatry", "chronic": True, "high_price": False, "refund_rate": "0.70"},
    "ONCOLOGY_ORAL": {"label": "Oncology, oral", "chronic": True, "high_price": True, "refund_rate": "0.90"},
    "BIOTHERAPY": {"label": "Biotherapy", "chronic": True, "high_price": True, "refund_rate": "0.90"},
    "HEPATITIS": {"label": "Hepatitis antivirals", "chronic": False, "high_price": True, "refund_rate": "0.90"},
    "ANTIBIOTIC": {"label": "Antibiotics", "chronic": False, "high_price": False, "refund_rate": "0.70"},
    "ANALGESIC": {"label": "Analgesics", "chronic": False, "high_price": False, "refund_rate": "0.50"},
    "GASTRO": {"label": "Gastro-intestinal", "chronic": False, "high_price": False, "refund_rate": "0.60"},
    "DERMATOLOGY": {"label": "Dermatology", "chronic": False, "high_price": False, "refund_rate": "0.50"},
}

INSURERS = ("CNSS", "MUTUELLE_A", "MUTUELLE_B")
# Only members of partner insurers get a health credit line: CIH advances against a refund that a partner
# insurer will actually pay. Everyone else pays full price at the pharmacy, as today.
ELIGIBLE_INSURERS = ("CNSS",)

# Wallet / payment constants
SANDBOX_OTP = "123456"
MCC_PHARMACY = "5912"  # Drug stores and pharmacies
REPAY_NOTE_PREFIX = "INSURETK_REPAY"

BAAS_SCOPES = (
    "onboarding:write accounts:read accounts:write webhooks:write consent:write "
    "consent:read collect:write einvoicing:write financing:write insights:read"
)
TOKEN_REFRESH_MARGIN_SECONDS = 5 * 60

# Story D (pharmacy mode, invoice advance)
INVOICE_ADVANCE_RATE_PERCENT = 80


def validate_policy() -> None:
    """Fail fast if a configured rate breaks the cap (rule 5)."""
    for band in ADVANCE_POLICY:
        if band.annual_rate > MAX_ANNUAL_RATE:
            raise ValueError(f"annual_rate {band.annual_rate} exceeds MAX_ANNUAL_RATE {MAX_ANNUAL_RATE}")


validate_policy()
