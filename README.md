# InsureTK for pharmacies

**At the pharmacy, an insured patient pays only their own share. CIH Bank pays the pharmacy the rest
immediately, as an advance on the patient's expected AMO refund. When the refund lands in the patient's
CIH wallet, it repays the advance automatically.** CIH is the lender; InsureTK is the technology layer
and never lends or holds funds.

CIH Bank University Hackathon Tour 2026 · Al Akhawayn University (Ifrane) · Track: Health & Social Vulnerability.

> All data is synthetic. Wallet, BaaS and CNSS calls run against mocks and are labelled **Sandbox** in the UI.
> See [docs/API_INTEGRATION_NOTE.md](docs/API_INTEGRATION_NOTE.md) for what is functional, simulated or future.

## Run it (Windows)

Requirements: Python 3.11+ (tested on 3.13), Node 18+ (tested on 22).

```powershell
npm run setup
```

```powershell
npm run dev
```

Then open <http://localhost:5173> and start from the **Demo control** tab (click **Reset & seed demo** first).
API docs: <http://127.0.0.1:8000/docs>.

`npm run setup` creates `.venv`, installs Python and frontend dependencies, copies `.env.example` to `.env`,
generates the synthetic dataset and trains the models. `npm run dev` starts:

| Port | Service | Status |
|---|---|---|
| 4010 | Prism mock of CIH BaaS Pro/TPE (needs `docs/cih/baas-pro-tpe-openapi.yaml`) | simulated |
| 4020 | Our FastAPI mock of the CIH Wallet API | simulated |
| 4030 | Our mock CNSS insurer | simulated |
| 8000 | InsureTK backend (FastAPI + SQLite) | functional |
| 5173 | Frontend (React + Vite + Tailwind) | functional |

> **Missing file:** `docs/cih/baas-pro-tpe-openapi.yaml` (and the Postman collection, Pitch Playbook) are not in
> the repo yet. Copy them from the hackathon pack into `docs/cih/`. Until then the backend answers BaaS calls with
> the example responses printed in the BaaS PDF (`BAAS_OFFLINE_FALLBACK=true`) and the demo panel shows
> "Offline: documented examples". We did not hand-write an OpenAPI file.

Other commands:

```powershell
npm test
```

```powershell
npm run test:unit
```

```powershell
npm run ml:train
```

`npm test` runs unit tests and the end-to-end story tests (it starts the wallet mock, CNSS mock and backend on
ports 14020/14030/18000 with a throwaway database, about 30 s).

## Demo stories

| Story | What happens | Key numbers |
|---|---|---|
| A · happy path | Salma buys 800 MAD of chronic cardio treatment. Score 0.96 → 90% advance at 9%. CNSS accepts. | patient 296 · CIH 504 · fee 1.86 · repaid 505.86 · Salma keeps 54.14 |
| B · rejected | Same sale, CNSS rejects → 3 monthly instalments, no penalty. | 3 × 168.62 |
| C · anomaly | Youssef's 4th biotherapy purchase in 7 days → advance 0, sale held for review. | pays 1,500 full price |
| D · invoice advance (stretch) | 12,000 MAD tiers-payant invoice to the insurer → CIH invoice advance. | 9,600 advanced · fee 144 |

Only verified members of a partner insurer (CNSS at launch) get a health credit line: onboarding checks the
AMO registration number against the CIN, last name and birth date with the insurer, and every sale re-checks
that rights are open. Everyone else pays full price, as today.

The UI has five tabs: Pharmacy counter, Patient phone, Ops (CIH's view), **Insurer · CNSS** (the insurer's own
back-office: claims queue, automatic checks, tariff, approve / partial / reject with reason codes, refund
payment runs, member rights) and Demo control. The insurer tab talks only to the mock insurer and never shows
CIH's advance or fee.

Click-by-click script: [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md).

## Layout

```
backend/app/config.py        all business rules and thresholds (rates, cap, credit line, instalments)
backend/app/services/        pricing (pure rules), onboarding, sales, repayments, advances (read models, story D)
backend/app/clients/         wallet.py, baas.py, cnss.py: every external call, OAuth2 token cache, phone redaction
backend/app/webhooks.py      CIH webhook receiver (HMAC, tolerance, dedup, async) + CNSS callback
backend/app/demo.py          demo-control endpoints
backend/tests/               unit tests (rules, HMAC vector, clients) + end-to-end stories A-D
mocks/wallet, mocks/cnss     FastAPI mocks; mocks/baas = Prism instructions
ml/                          generate_data.py (synthetic rules), train.py, score.py, artifacts/ (models, metrics, calibration plot)
frontend/                    four views: Pharmacy counter, Patient phone, Ops (CIH), Demo control
docs/                        CIH pack (docs/cih), contract placeholders FR/AR, demo script, API integration note
```

## Business rules (backend/app/config.py)

- Health credit line opened once at onboarding (2,000 MAD), `OFFERED` → `ACTIVE` after the 7-day offer period
  (Law 31-08). `DEMO_SKIP_OFFER_PERIOD=true` activates immediately for the demo.
- Advance = `min(advance_share × expected_refund, available credit)`; the patient's own share is never advanced.
- Policy by score: ≥0.90 → 90% at 9% · 0.75–0.90 → 80% at 12% · 0.60–0.75 → 60% at 14% (flagged) · <0.60 or anomaly → review.
- Fee = `advance × annual_rate × expected_days / 365`, rate capped by `MAX_ANNUAL_RATE = 0.14`
  (**placeholder: Bank Al-Maghrib sets the real maximum; check with CIH**).
- Repayment order: principal → fee → remainder to the patient. Rejection or shortfall → 3 instalments, no penalty.
- Data minimisation: drug class code only; consent recorded before scoring; data deletion in patient settings.
- No shared bad-payer list: each pharmacy sees only its own sales; the risk view is internal to CIH.

## ML (synthetic)

20,000 seeded synthetic claims (generating rules are comments in `ml/generate_data.py`).
`p_accept`: HistGradientBoosting + isotonic calibration (AUC 0.84, Brier 0.077 on held-out synthetic data).
`expected_refund` and `expected_days`: HistGradientBoosting regressors. `anomaly`: IsolationForest + rule
(≥3 purchases of the same high-price class within 7 days). Metrics and calibration plot: `ml/artifacts/`.
The quote uses the mock insurer's tariff for the expected refund and shows the model's estimate next to it.
