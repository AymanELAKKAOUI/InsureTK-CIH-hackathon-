"""Train the four models on the synthetic dataset and save them to ml/artifacts/.

1. HistGradientBoostingClassifier + CalibratedClassifierCV -> p_accept (AUC, Brier, calibration plot)
2. HistGradientBoostingRegressor -> expected_refund (trained on accepted claims)
3. HistGradientBoostingRegressor -> expected_days (trained on accepted claims)
4. IsolationForest (+ business rule in score.py) -> anomaly

Run: .venv\\Scripts\\python ml\\train.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.calibration import CalibratedClassifierCV, calibration_curve  # noqa: E402
from sklearn.compose import ColumnTransformer  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor, IsolationForest  # noqa: E402
from sklearn.metrics import brier_score_loss, mean_absolute_error, roc_auc_score  # noqa: E402
from sklearn.model_selection import train_test_split  # noqa: E402
from sklearn.pipeline import Pipeline  # noqa: E402
from sklearn.preprocessing import OrdinalEncoder  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from catalog import ANOMALY_FEATURES, CAT_FEATURES, FEATURES, NUM_FEATURES  # noqa: E402
from generate_data import OUT as DATA_PATH, generate  # noqa: E402

ART = HERE / "artifacts"
SEED = 2026


def preprocessor() -> ColumnTransformer:
    return ColumnTransformer(
        [("cat", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1), CAT_FEATURES),
         ("num", "passthrough", NUM_FEATURES)],
        verbose_feature_names_out=False,
    )


def cat_mask() -> list[bool]:
    return [True] * len(CAT_FEATURES) + [False] * len(NUM_FEATURES)


def main() -> None:
    ART.mkdir(exist_ok=True)
    df = pd.read_csv(DATA_PATH) if DATA_PATH.exists() else generate()
    X, y = df[FEATURES], df["accepted"]
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=SEED, stratify=y)

    # 1. acceptance probability, calibrated
    base = Pipeline([("prep", preprocessor()),
                     ("hgb", HistGradientBoostingClassifier(categorical_features=cat_mask(), max_iter=300,
                                                            learning_rate=0.06, random_state=SEED))])
    clf = CalibratedClassifierCV(base, method="isotonic", cv=3)
    clf.fit(X_tr, y_tr)
    p_te = clf.predict_proba(X_te)[:, 1]
    auc, brier = roc_auc_score(y_te, p_te), brier_score_loss(y_te, p_te)

    frac_pos, mean_pred = calibration_curve(y_te, p_te, n_bins=10, strategy="quantile")
    fig, ax = plt.subplots(figsize=(5, 5))
    ax.plot([0, 1], [0, 1], "--", color="#999", label="Perfect calibration")
    ax.plot(mean_pred, frac_pos, "o-", color="#0b6e4f", label="InsureTK p_accept")
    ax.set_xlabel("Predicted acceptance probability")
    ax.set_ylabel("Observed acceptance rate")
    ax.set_title(f"Calibration (synthetic data)\nAUC {auc:.3f} | Brier {brier:.3f}")
    ax.legend(loc="upper left")
    fig.tight_layout()
    fig.savefig(ART / "calibration.png", dpi=150)
    plt.close(fig)

    # 2 + 3. refund amount and days, trained on accepted claims
    acc = df[df.accepted == 1]
    Xa = acc[FEATURES]
    Xa_tr, Xa_te, r_tr, r_te, d_tr, d_te = train_test_split(
        Xa, acc["refund_amount"], acc["days_to_refund"], test_size=0.2, random_state=SEED)

    def reg() -> Pipeline:
        return Pipeline([("prep", preprocessor()),
                         ("hgb", HistGradientBoostingRegressor(categorical_features=cat_mask(), max_iter=300,
                                                               learning_rate=0.06, random_state=SEED))])

    refund_model = reg().fit(Xa_tr, r_tr)
    days_model = reg().fit(Xa_tr, d_tr)
    refund_mae = mean_absolute_error(r_te, refund_model.predict(Xa_te))
    days_mae = mean_absolute_error(d_te, days_model.predict(Xa_te))

    # 4. anomaly: IsolationForest on behavioural features (the >=3-in-7-days rule is applied in score.py)
    iforest = IsolationForest(n_estimators=200, contamination=0.01, random_state=SEED)
    iforest.fit(df[ANOMALY_FEATURES])
    flagged = iforest.predict(df[ANOMALY_FEATURES]) == -1
    burst_recall = float(flagged[df.is_burst == 1].mean()) if df.is_burst.sum() else 0.0

    joblib.dump(clf, ART / "p_accept.joblib")
    joblib.dump(refund_model, ART / "expected_refund.joblib")
    joblib.dump(days_model, ART / "expected_days.joblib")
    joblib.dump(iforest, ART / "anomaly_iforest.joblib")

    # reference values for "reasons" (typical value of each driver in the training data)
    reference = {c: (X[c].mode()[0] if c in CAT_FEATURES else float(X[c].median())) for c in FEATURES}
    reference["coverage_active"] = 1
    reference["docs_complete"] = 1
    metrics = {
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": {"rows": int(len(df)), "acceptance_rate": round(float(y.mean()), 4), "synthetic": True},
        "p_accept": {"auc": round(float(auc), 4), "brier": round(float(brier), 4),
                     "calibration": {"mean_pred": [round(float(v), 4) for v in mean_pred],
                                     "frac_pos": [round(float(v), 4) for v in frac_pos]}},
        "expected_refund": {"mae_mad": round(float(refund_mae), 2)},
        "expected_days": {"mae_days": round(float(days_mae), 2)},
        "anomaly": {"iforest_flag_rate": round(float(flagged.mean()), 4),
                    "iforest_recall_on_bursts": round(burst_recall, 4),
                    "rule": ">= 3 prior purchases of the same high-price class within 7 days"},
        "reference_values": {k: (v if isinstance(v, str) else float(v)) for k, v in reference.items()},
    }
    (ART / "metrics.json").write_text(json.dumps(metrics, indent=2))
    print(json.dumps({k: v for k, v in metrics.items() if k != "reference_values"}, indent=2))


if __name__ == "__main__":
    np.random.seed(SEED)
    main()
