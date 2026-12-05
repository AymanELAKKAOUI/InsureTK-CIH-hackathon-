"""M2: business rules. Story A and B numbers must match CLAUDE.md exactly."""
from decimal import Decimal

import pytest

from app import config
from app.services import pricing

D = Decimal


def story_a_quote():
    return pricing.build_quote(
        total=D("800"), expected_refund=D("560"), p_accept=0.95, expected_days=15,
        anomaly=False, available_credit=config.CREDIT_LINE_LIMIT,
    )


def test_story_a_quote_numbers():
    q = story_a_quote()
    assert q.advance == D("504.00")
    assert q.patient_share == D("296.00")
    assert q.fee == D("1.86")
    assert q.annual_rate == D("0.09")
    assert q.total_to_repay == D("505.86")
    assert q.decision == "AUTO"


def test_story_a_waterfall_accept():
    q = story_a_quote()
    w = pricing.repayment_waterfall(D("560"), q.advance, q.fee)
    assert w.to_cih == D("505.86")
    assert w.to_principal == D("504.00") and w.to_fee == D("1.86")
    assert w.to_patient == D("54.14")
    assert w.remaining == D("0.00")


def test_story_b_rejection_instalments():
    q = story_a_quote()
    w = pricing.repayment_waterfall(D("0"), q.advance, q.fee)
    assert w.remaining == D("505.86")
    plan = pricing.instalment_schedule(w.remaining)
    assert plan == [D("168.62"), D("168.62"), D("168.62")]
    assert sum(plan) == D("505.86")


def test_instalments_last_absorbs_rounding():
    plan = pricing.instalment_schedule(D("100.00"))
    assert plan == [D("33.33"), D("33.33"), D("33.34")]


def test_partial_refund_principal_then_fee_then_plan():
    w = pricing.repayment_waterfall(D("400"), D("504"), D("1.86"))
    assert w.to_principal == D("400.00") and w.to_fee == D("0.00") and w.to_patient == D("0.00")
    assert w.remaining_principal == D("104.00") and w.remaining_fee == D("1.86")
    w2 = pricing.repayment_waterfall(D("505"), D("504"), D("1.86"))
    assert w2.to_principal == D("504.00") and w2.to_fee == D("1.00") and w2.remaining_fee == D("0.86")


@pytest.mark.parametrize(
    "p,share,rate,decision",
    [
        (0.95, "0.90", "0.09", "AUTO"),
        (0.90, "0.90", "0.09", "AUTO"),
        (0.85, "0.80", "0.12", "AUTO"),
        (0.75, "0.80", "0.12", "AUTO"),
        (0.70, "0.60", "0.14", "AUTO_FLAGGED"),
        (0.60, "0.60", "0.14", "AUTO_FLAGGED"),
    ],
)
def test_policy_bands(p, share, rate, decision):
    pol = pricing.select_policy(p, anomaly=False)
    assert pol.advance_share == D(share) and pol.annual_rate == D(rate) and pol.decision == decision


def test_policy_review_low_score_or_anomaly():
    assert pricing.select_policy(0.59, anomaly=False).decision == "REVIEW"
    assert pricing.select_policy(0.99, anomaly=True).decision == "REVIEW"


def test_story_c_anomaly_means_zero_advance_full_price():
    q = pricing.build_quote(D("1500"), D("1350"), 0.97, 15, anomaly=True, available_credit=D("2000"))
    assert q.advance == D("0") and q.patient_share == D("1500.00") and q.decision == "REVIEW" and q.fee == D("0")


def test_advance_capped_by_credit_line():
    q = pricing.build_quote(D("5000"), D("4500"), 0.95, 15, anomaly=False, available_credit=D("2000"))
    assert q.advance == D("2000.00")
    assert q.patient_share == D("3000.00")


def test_never_advance_patient_share():
    # Advance is a share of the expected refund only, never of the patient's own part.
    q = pricing.build_quote(D("800"), D("560"), 0.99, 15, anomaly=False, available_credit=D("2000"))
    assert q.advance <= q.expected_refund
    assert q.patient_share >= q.total - q.expected_refund


def test_rate_cap_enforced():
    with pytest.raises(ValueError):
        pricing.compute_fee(D("100"), config.MAX_ANNUAL_RATE + D("0.01"), 15)
    for band in config.ADVANCE_POLICY:
        assert band.annual_rate <= config.MAX_ANNUAL_RATE


def test_expected_loss():
    assert pricing.expected_loss(0.95, D("504")) == D("5.04")


def test_money_half_up():
    assert pricing.money("1.865") == D("1.87")
    assert pricing.money("1.864") == D("1.86")


def test_ml_catalog_refund_rates_match_config():
    import sys

    sys.path.insert(0, str(config.ROOT_DIR / "ml"))
    from catalog import DRUG_CLASSES as ML

    assert set(ML) == set(config.DRUG_CLASSES)
    for k, v in config.DRUG_CLASSES.items():
        assert D(v["refund_rate"]) == D(str(ML[k][2])), k
