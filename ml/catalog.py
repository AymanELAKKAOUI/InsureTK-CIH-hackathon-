"""Synthetic drug-class catalogue used by the data generator and the scorer.

All numbers are SYNTHETIC demo values: not real prices, not real AMO tariffs.
refund_rate must stay in sync with backend/app/config.py DRUG_CLASSES (a test checks it).
"""

# class: (median reference price MAD, price spread sigma, refund_rate, chronic, high_price, popularity weight)
DRUG_CLASSES: dict[str, tuple[float, float, float, bool, bool, float]] = {
    "CARDIO_CHRONIC":      (750.0, 0.30, 0.70, True,  False, 0.16),
    "DIABETES_ORAL":       (250.0, 0.30, 0.70, True,  False, 0.12),
    "INSULIN":             (420.0, 0.25, 0.80, True,  False, 0.07),
    "RESPIRATORY_CHRONIC": (300.0, 0.30, 0.70, True,  False, 0.08),
    "PSYCHIATRY":          (350.0, 0.35, 0.70, True,  False, 0.06),
    "ONCOLOGY_ORAL":       (3200.0, 0.35, 0.90, True,  True,  0.03),
    "BIOTHERAPY":          (1500.0, 0.35, 0.90, True,  True,  0.03),
    "HEPATITIS":           (2600.0, 0.30, 0.90, False, True,  0.02),
    "ANTIBIOTIC":          (90.0,  0.40, 0.70, False, False, 0.16),
    "ANALGESIC":           (45.0,  0.40, 0.50, False, False, 0.12),
    "GASTRO":              (120.0, 0.40, 0.60, False, False, 0.09),
    "DERMATOLOGY":         (150.0, 0.40, 0.50, False, False, 0.06),
}

INSURERS = ["CNSS", "MUTUELLE_A", "MUTUELLE_B"]
INSURER_WEIGHTS = [0.70, 0.20, 0.10]
# Mean days to refund by insurer (synthetic)
INSURER_DAYS = {"CNSS": (15.0, 2.0), "MUTUELLE_A": (25.0, 4.0), "MUTUELLE_B": (40.0, 7.0)}

HIGH_PRICE_CLASSES = {k for k, v in DRUG_CLASSES.items() if v[4]}
ANOMALY_RULE_MIN_PRIOR = 3  # >= 3 prior purchases of the same high-price class in 7 days

CAT_FEATURES = ["drug_class", "insurer"]
NUM_FEATURES = [
    "price", "reference_price", "price_ratio", "coverage_active", "docs_complete", "days_since_prescription",
    "patient_prior_claims", "patient_prior_rejections", "pharmacy_id", "month", "same_class_7d",
]
FEATURES = CAT_FEATURES + NUM_FEATURES
ANOMALY_FEATURES = ["price", "price_ratio", "same_class_7d", "days_since_prescription", "patient_prior_claims"]
