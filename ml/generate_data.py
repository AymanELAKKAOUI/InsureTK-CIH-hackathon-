"""Generate a SYNTHETIC, seeded claims dataset (~20,000 rows) -> ml/data/claims.csv.

Everything here is invented for the demo. The generating rules are written below so the jury can
see exactly how the data was made. No real patient, pharmacy, price or AMO tariff is used.

Run: .venv\\Scripts\\python ml\\generate_data.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from catalog import DRUG_CLASSES, HIGH_PRICE_CLASSES, INSURER_DAYS, INSURER_WEIGHTS, INSURERS  # noqa: E402

SEED = 2026
N = 20_000
OUT = Path(__file__).resolve().parent / "data" / "claims.csv"


def generate(n: int = N, seed: int = SEED) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    classes = list(DRUG_CLASSES)
    weights = np.array([DRUG_CLASSES[c][5] for c in classes])
    weights /= weights.sum()

    # RULE 1: drug class drawn by popularity; chronic classes dominate pharmacy volume.
    drug_class = rng.choice(classes, size=n, p=weights)
    median = np.array([DRUG_CLASSES[c][0] for c in drug_class])
    sigma = np.array([DRUG_CLASSES[c][1] for c in drug_class])
    refund_rate = np.array([DRUG_CLASSES[c][2] for c in drug_class])
    high_price = np.isin(drug_class, list(HIGH_PRICE_CLASSES))

    # RULE 2: reference price is lognormal around the class median.
    reference_price = np.round(median * rng.lognormal(0, sigma), 2)
    # RULE 3: most sales are at the reference price; 25% deviate (brand vs generic), 3% are strongly overpriced.
    price_ratio = np.where(rng.random(n) < 0.75, 1.0, rng.uniform(0.8, 1.3, n))
    price_ratio = np.where(rng.random(n) < 0.03, rng.uniform(1.3, 2.0, n), price_ratio)
    price = np.round(reference_price * price_ratio, 2)

    # RULE 4: administrative state. 95% have active coverage, 90% have complete documents.
    coverage_active = (rng.random(n) < 0.95).astype(int)
    docs_complete = (rng.random(n) < 0.90).astype(int)
    # RULE 5: days since prescription ~ exponential(mean 5), capped at 90.
    days_since_prescription = np.minimum(rng.exponential(5, n).round().astype(int), 90)

    # RULE 6: patient history. 10% of patients are "fragile" with more past rejections.
    patient_prior_claims = rng.poisson(6, n)
    fragile = rng.random(n) < 0.10
    rej_p = np.where(fragile, 0.35, 0.04)
    patient_prior_rejections = rng.binomial(patient_prior_claims, rej_p)

    pharmacy_id = rng.integers(1, 51, n)
    insurer = rng.choice(INSURERS, size=n, p=INSURER_WEIGHTS)
    month = rng.integers(1, 13, n)

    # RULE 7: purchases of the same class in the last 7 days. Usually 0 (or 1 for chronic);
    # 1.5% of high-price rows are abusive bursts of 3 to 6 purchases.
    chronic = np.array([DRUG_CLASSES[c][3] for c in drug_class])
    same_class_7d = np.where(chronic, rng.binomial(1, 0.15, n), rng.binomial(1, 0.05, n))
    burst = high_price & (rng.random(n) < 0.015)
    same_class_7d = np.where(burst, rng.integers(3, 7, n), same_class_7d)

    # RULE 8 (target `accepted`): logistic model driven mostly by coverage, documents,
    # prescription age and prior rejections.
    insurer_offset = pd.Series(insurer).map({"CNSS": 0.0, "MUTUELLE_A": -0.2, "MUTUELLE_B": -0.4}).to_numpy()
    logit = (
        3.2
        - 4.5 * (1 - coverage_active)
        - 2.2 * (1 - docs_complete)
        - 0.04 * days_since_prescription
        - 1.5 * (days_since_prescription > 30)
        - 0.8 * patient_prior_rejections
        + 0.05 * np.minimum(patient_prior_claims, 10)
        - 0.8 * (price_ratio > 1.3)
        - 1.0 * ((same_class_7d >= 3) & high_price)
        + insurer_offset
    )
    p = 1 / (1 + np.exp(-logit))
    accepted = (rng.random(n) < p).astype(int)

    # RULE 9 (target `refund_amount`): refund = class rate x min(price, reference price);
    # 5% of accepted claims are partially refunded (50-90%). Rejected -> 0.
    base_refund = refund_rate * np.minimum(price, reference_price)
    partial = rng.random(n) < 0.05
    refund_amount = np.where(partial, base_refund * rng.uniform(0.5, 0.9, n), base_refund)
    refund_amount = np.round(np.where(accepted == 1, refund_amount, 0.0), 2)

    # RULE 10 (target `days_to_refund`): depends on the insurer, +2 days in July/August.
    mu = pd.Series(insurer).map({k: v[0] for k, v in INSURER_DAYS.items()}).to_numpy()
    sd = pd.Series(insurer).map({k: v[1] for k, v in INSURER_DAYS.items()}).to_numpy()
    days_to_refund = np.maximum(3, np.round(rng.normal(mu, sd) + 2 * np.isin(month, [7, 8]))).astype(int)

    return pd.DataFrame({
        "drug_class": drug_class, "price": price, "reference_price": reference_price,
        "price_ratio": np.round(price_ratio, 3), "coverage_active": coverage_active, "docs_complete": docs_complete,
        "days_since_prescription": days_since_prescription, "patient_prior_claims": patient_prior_claims,
        "patient_prior_rejections": patient_prior_rejections, "pharmacy_id": pharmacy_id, "insurer": insurer,
        "month": month, "same_class_7d": same_class_7d,
        "accepted": accepted, "refund_amount": refund_amount, "days_to_refund": days_to_refund,
        "is_burst": burst.astype(int),  # ground truth for the anomaly check, not a model feature
    })


if __name__ == "__main__":
    df = generate()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False)
    print(f"wrote {len(df)} synthetic claims to {OUT}")
    print(f"acceptance rate {df.accepted.mean():.3f}, bursts {df.is_burst.sum()}")
