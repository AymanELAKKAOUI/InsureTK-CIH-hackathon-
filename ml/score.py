"""score_claim(features) -> {"p_accept","expected_refund","expected_days","anomaly","reasons"}.

Loaded by the backend. Models come from ml/artifacts/ (run ml/train.py first). If the artifacts
are missing, a transparent rule-based fallback is used and flagged as such.
"""
from __future__ import annotations

import json
import math
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from catalog import (  # noqa: E402
    ANOMALY_FEATURES, ANOMALY_RULE_MIN_PRIOR, DRUG_CLASSES, FEATURES, HIGH_PRICE_CLASSES,
)

ART = HERE / "artifacts"

# Human-readable labels for the drivers we explain
REASON_TEXT = {
    "coverage_active": lambda v: "Insurance coverage active" if v else "Insurance coverage NOT active",
    "docs_complete": lambda v: "Prescription documents complete" if v else "Prescription documents incomplete",
    "days_since_prescription": lambda v: f"Prescription {int(v)} days old",
    "patient_prior_rejections": lambda v: f"{int(v)} past rejected claim(s)",
    "patient_prior_claims": lambda v: f"{int(v)} past claims on file",
    "price_ratio": lambda v: f"Price {v:.2f}x the reference price",
    "same_class_7d": lambda v: f"{int(v)} purchase(s) of this class in the last 7 days",
    "insurer": lambda v: f"Insurer {v}",
}


@lru_cache(maxsize=1)
def _load():
    try:
        import joblib

        models = {name: joblib.load(ART / f"{name}.joblib")
                  for name in ("p_accept", "expected_refund", "expected_days", "anomaly_iforest")}
        meta = json.loads((ART / "metrics.json").read_text())
        return models, meta
    except Exception:
        return None, None


def warm_up() -> None:
    """Load the models and run one prediction so the first real quote is fast."""
    if _load()[0] is not None:
        score_claim({"drug_class": "CARDIO_CHRONIC", "price": 800})


def model_available() -> bool:
    return _load()[0] is not None


def complete_features(f: dict) -> dict:
    """Fill defaults and derived fields so callers can pass a partial dict."""
    out = dict(f)
    out.setdefault("drug_class", "CARDIO_CHRONIC")
    out["price"] = float(out.get("price", 0))
    out["reference_price"] = float(out.get("reference_price") or out["price"])
    out["price_ratio"] = round(out["price"] / out["reference_price"], 3) if out["reference_price"] else 1.0
    out["coverage_active"] = int(bool(out.get("coverage_active", 1)))
    out["docs_complete"] = int(bool(out.get("docs_complete", 1)))
    for k, d in (("days_since_prescription", 2), ("patient_prior_claims", 0), ("patient_prior_rejections", 0),
                 ("pharmacy_id", 1), ("month", 12), ("same_class_7d", 0)):
        out[k] = int(out.get(k, d) or 0)
    out.setdefault("insurer", "CNSS")
    return out


def anomaly_rule(f: dict) -> bool:
    return f["drug_class"] in HIGH_PRICE_CLASSES and f["same_class_7d"] >= ANOMALY_RULE_MIN_PRIOR


def _frame(rows: list[dict]):
    import pandas as pd

    return pd.DataFrame(rows)[FEATURES]


def _fallback(f: dict) -> dict:
    logit = 3.2 - 4.5 * (1 - f["coverage_active"]) - 2.2 * (1 - f["docs_complete"]) \
        - 0.04 * f["days_since_prescription"] - 0.8 * f["patient_prior_rejections"]
    rate = DRUG_CLASSES.get(f["drug_class"], (0, 0, 0.7))[2]
    rule = anomaly_rule(f)
    return {"p_accept": round(1 / (1 + math.exp(-logit)), 4),
            "expected_refund": round(rate * min(f["price"], f["reference_price"]), 2),
            "expected_days": 15, "anomaly": rule, "anomaly_rule": rule, "anomaly_score": None,
            "reasons": ["Model not trained: rule-based fallback (run ml/train.py)"], "model": "fallback"}


def score_claim(features: dict) -> dict:
    f = complete_features(features)
    models, meta = _load()
    if models is None:
        return _fallback(f)

    # Build the "what if this driver were typical" rows first, then score everything in ONE batch.
    ref = meta.get("reference_values", {})
    rows, keys = [], []
    for k in ("coverage_active", "docs_complete", "days_since_prescription", "patient_prior_rejections",
              "patient_prior_claims", "price_ratio", "same_class_7d", "insurer"):
        if k in ref and f[k] != ref[k]:
            alt = dict(f)
            alt[k] = ref[k]
            if k == "price_ratio":
                alt["price"] = f["reference_price"] * float(ref[k])
            rows.append(alt)
            keys.append(k)
    X_all = _frame([f] + rows)
    probs = models["p_accept"].predict_proba(X_all)[:, 1]
    X = X_all.iloc[[0]]
    p = float(probs[0])
    refund = max(0.0, float(models["expected_refund"].predict(X)[0]))
    days = max(1, int(round(float(models["expected_days"].predict(X)[0]))))

    iso = models["anomaly_iforest"]
    iso_X = X[ANOMALY_FEATURES]
    iso_score = float(iso.decision_function(iso_X)[0])
    iso_flag = bool(iso.predict(iso_X)[0] == -1)
    rule = anomaly_rule(f)
    anomaly = rule or iso_flag

    # Reasons: how much p_accept moves when each driver is set back to its typical training value.
    drivers = sorted(((k, p - float(a)) for k, a in zip(keys, probs[1:])), key=lambda t: -abs(t[1]))
    reasons = []
    if rule:
        reasons.append(f"ANOMALY: {f['same_class_7d']} purchases of high-price class {f['drug_class']} in 7 days")
    elif iso_flag:
        reasons.append("ANOMALY: unusual purchase pattern (IsolationForest)")
    for k, delta in drivers:
        if len(reasons) >= 3 or abs(delta) < 0.001:  # ignore drivers that move p_accept by < 0.1 pt
            break
        sign = "+" if delta >= 0 else "-"
        reasons.append(f"{REASON_TEXT[k](f[k])} ({sign}{abs(delta) * 100:.1f} pts)")
    defaults = ["Insurance coverage active", "Prescription documents complete",
                f"Prescription {f['days_since_prescription']} days old"]
    for d in defaults:
        if len(reasons) >= 3:
            break
        if not any(r.startswith(d.split(" ")[0] + " " + d.split(" ")[1]) for r in reasons):
            reasons.append(d)

    return {"p_accept": round(p, 4), "expected_refund": round(refund, 2), "expected_days": days,
            "anomaly": anomaly, "anomaly_rule": rule, "anomaly_score": round(iso_score, 4),
            "reasons": reasons[:3], "model": meta.get("trained_at", "trained")}


def model_metrics() -> dict | None:
    _, meta = _load()
    if not meta:
        return None
    return {k: v for k, v in meta.items() if k != "reference_values"}


if __name__ == "__main__":
    print(score_claim({"drug_class": "CARDIO_CHRONIC", "price": 800, "insurer": "CNSS", "patient_prior_claims": 6}))
    print(score_claim({"drug_class": "BIOTHERAPY", "price": 1500, "same_class_7d": 3, "patient_prior_claims": 6}))
