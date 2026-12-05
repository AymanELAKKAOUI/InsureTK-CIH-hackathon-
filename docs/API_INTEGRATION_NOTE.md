# API integration note

What the jury should know (Pitch Playbook, block 6): which calls are **functional** (our code, running for real),
**simulated** (CIH APIs through mocks, or our mock insurer), or **future** (needs CIH production access or partners).

Source documents: `01_CIH_Wallet_API_Documentation_v2.0.20.pdf`, `02_CIH_BaaS_Pro_TPE_API_Documentation_v1.0.pdf`.

## Functional (our own code, really running)

| Component | Where |
|---|---|
| Advance policy, fee with rate cap, repayment waterfall, instalment plans | `backend/app/services/pricing.py`, `repayments.py` |
| Ledger (patients, credit lines, sales, advances, repayments, instalments, audit trail) | `backend/app/models.py` (SQLite) |
| ML scoring: p_accept (calibrated), expected refund, expected days, anomaly + top-3 reasons | `ml/`, `/score`, `/sales/quote` |
| CIH webhook receiver: HMAC-SHA256 check, 5-minute tolerance, dedup on event id, async processing | `backend/app/webhooks.py` (tested with the documented vector) |
| OAuth2 client-credentials token cache (per scope, refreshed 5 min early), `Idempotency-Key` on create calls, `Prefer` scenarios | `backend/app/clients/` |
| Phone redaction in logs (`2126XXXX4567`), drug class only (no medicine/diagnosis) | `backend/app/clients/base.py`, `config.py` |
| UI: pharmacy counter, patient phone (FR/AR terms), CIH ops view, demo control | `frontend/` |

## Simulated

### CIH Wallet API (our FastAPI mock, port 4020, `mocks/wallet`)

Balances kept in memory per `contractId`, OTP `123456`, documented JSON shapes, typo fields `Amout` / `clentNote`
accepted with both spellings, balances returned with a comma decimal.

| Use | Call | Path | Status |
|---|---|---|---|
| OAuth2 token | getOauth2Token | `POST /invoke/pub.apigateway.oauth2/getAccessToken` | simulated |
| Patient wallet pre-creation | PreCreateClientAccount | `POST /1.0/wallet?state=precreate` | simulated |
| Patient wallet activation | ActivateClientAccount | `POST /1.0/wallet?state=activate` | simulated |
| Balance | GetAccountBalance | `GET /1.0/wallet/balance` | simulated |
| History | GetClientHistoric | `GET /1.0/wallet/operations` | simulated (mock only; not shown in UI yet) |
| Pharmacy merchant wallet | MerchantCreation, MerchantActivation | `POST /2.0/merchants`, `POST /2.0/merchant/activate` | simulated |
| QR for the patient's share | GetQrCodeDynamique | `POST /1.0/wallet/pro/qrcode/dynamic` | simulated (real PNG QR) |
| Patient pays share | WalletToMerchant simulation → OTP → confirmation (MCC 5912) | `/1.0/wallet/Transfer/WalletToMerchant` | simulated |
| **CIH disburses the advance** | MerchantCashIn simulation → confirmation | `/2.0/merchant/cash/in/*` | simulated (funded from `CIH_DISBURSEMENT`) |
| CNSS refund lands in the wallet | Cash IN V2 simulation → confirmation | `/2.0/transfer/cash/in/*` | simulated (called by the mock CNSS) |
| **Auto-repayment to CIH** | WalletToMerchant to `CIH_COLLECTION`, note `INSURETK_REPAY <advanceId>` | `/1.0/wallet/Transfer/WalletToMerchant` | simulated (OTP auto-filled; see future) |
| Family health pot | WalletToWallet simulation → OTP → confirmation | `/1.0/wallet/transfer/wallet` | simulated |
| Status, reconciliation J-1 | CheckTransactionStatus, ReconciliationTransaction | `/2.0/transaction/status`, `/2.0/transaction/reconciliation/j1` | simulated (client + mock; not used in the demo flow) |

### CIH BaaS Pro/TPE (Prism on port 4010 serving `docs/cih/baas-pro-tpe-openapi.yaml`)

| Use | Call | Path | Status |
|---|---|---|---|
| Pharmacy onboarding | SubmitKYB → SubmitKYC → VerifyIdentityProof → SignAgreement → CreateAccount (`merchantEnabled`) | `/onboarding/kyb`, `/onboarding/kyc`, `/identity/proof`, `/onboarding/esign`, `POST /accounts` | simulated |
| Notifications | CreateWebhookSubscription | `POST /webhooks/subscriptions` | simulated (signing secret stored) |
| Patient consent before scoring | CreateConsent (`SCORING_FINANCEMENT`, `PARTAGE_DONNEES_COMPTE`, `APP_PARTENAIRE`) | `POST /consent` | simulated |
| Patient data deletion | DeleteSubjectData | `DELETE /subject/{subjectId}/data` | simulated |
| Pharmacy dashboard | GetCashFlowForecast | `GET /insights/cash-flow-forecast` | simulated |
| Story D | CreateInvoice → CheckFinancingEligibility (`AVANCE_FACTURE`) → RequestInvoiceAdvance | `/einvoicing/invoices`, `/financing/eligibility`, `/financing/invoice-advance` | simulated |
| Card payers fallback | CreatePaymentLink, CreateQrCode | `/payment-links`, `/qr-codes` | client written, not wired to the UI |
| Working capital | GetWorkingCapital | `/insights/working-capital` | client written, not wired to the UI |

**Current state:** `baas-pro-tpe-openapi.yaml` was not in the pack we received, so Prism is not running yet. The BaaS
client falls back to the example responses printed in the BaaS PDF (`backend/app/clients/baas_examples.py`,
`BAAS_OFFLINE_FALLBACK=true`). The demo panel shows which mode is active. Prism also validates our requests, so
re-run the demo with Prism once the file is in `docs/cih/`.

### Mock CNSS insurer (ours, port 4030, `mocks/cnss`)

There is no public CNSS API, so this mock plays a realistic insurer back-office. It has its own
**Insurer · CNSS** tab in the UI, separate from the CIH Ops view. The insurer sees only the claim: member
immatriculation, pharmacy, drug class, price and prescription date. It **never sees CIH's advance, fee or credit
line**, and the payout wallet is masked.

| Call | Path | Who calls it |
|---|---|---|
| Member eligibility | `POST /members/verify` (registration no., CIN, last name, birth date) → yes/no only | InsureTK at patient onboarding |
| Coverage check | `POST /coverage/check` (registration no.) | InsureTK at every quote |
| Claim intake (télétransmission) | `POST /claims` (items, `prescriptionDate`, `docsComplete`, `pharmacyRef`) | InsureTK after disbursement |
| Claims queue / file | `GET /backoffice/claims?status=`, `POST /backoffice/claims/{n}/open` | insurer agent |
| Decision with reason code | `POST /backoffice/claims/{n}/review` (`ACCEPT` / `PARTIAL` / `REJECT`, `reasonCode`, `comment`) | insurer agent |
| Refund payment batch | `POST /backoffice/payment-runs`: Cash IN V2 to each approved claim's wallet, then calls our `POST /webhooks/cnss` | insurer |
| Member rights | `GET /backoffice/members`, `POST /backoffice/members/{ref}/status` | insurer |
| Stats, reasons | `GET /backoffice/stats`, `GET /backoffice/reasons` | insurer portal |
| Demo shortcut | `POST /demo/claims/{n}/decide`: review and pay at once | Demo control |

**Who gets an advance (eligibility).** Only members of a partner insurer (`ELIGIBLE_INSURERS` in
`config.py`, CNSS at launch) with open rights get a credit line. At onboarding, after `CreateConsent`, InsureTK
sends the AMO registration number, CIN, last name and birth date to the insurer, which answers yes or no without
sending identity data back. Outcomes: `VERIFIED`, `NOT_PARTNER`, `NOT_MEMBER`, `IDENTITY_MISMATCH`,
`RIGHTS_CLOSED`, `ALREADY_LINKED` (one membership can only be linked to one wallet). We store the registration
number (needed to file claims), never the CIN or birth date. Anyone not verified gets no credit line and pays
full price at the pharmacy; their quote is refused with a clear message. Rights are re-checked at every sale.
The member registry in the mock is synthetic. A real eligibility check needs an agreement with the insurer.

Automatic checks run on each claim: rights open, documents complete, prescription under 90 days, reimbursable
class, no duplicate in 2 days. They produce a suggested decision; the agent decides. Approving at an amount other
than the tariff becomes `PARTIAL` (reason `BASE_PLAFONNEE`). A rejection is sent to InsureTK at once. An approval
is paid at the next payment run. The reason code is stored on our advance (`claim_reason`); it is an
administrative code, never medical detail. Tariff rates and rules are synthetic sandbox values, not real AMO
tariffs.

## Future (needs CIH production access or partners)

| Item | Why it is not in the MVP |
|---|---|
| Live CIH API gateway (VPN + mTLS, real client credentials) | Sandbox only during the hackathon (BaaS doc 3: mTLS required in production) |
| Signed debit authorisation for auto-repayment and instalments | Production repayment must not rely on OTP prompts; the mock auto-fills OTP and logs it |
| CIH core banking for disbursement (instead of MerchantCashIn from a wallet) | CIH internal systems |
| Real CNSS / mutuelle connection (coverage, claims, refunds) | No public API; needs an agreement |
| Pharmacy software (POS) integration | Each software vendor |
| Real maximum rate (Bank Al-Maghrib) and credit-line contract text | `MAX_ANNUAL_RATE = 0.14` and the FR/AR contracts are placeholders |

## Open questions for CIH (TODO(CIH-doc))

1. **CreateConsent `subjectId`** (BaaS 5.3.1) is documented as a `personId`/`onboardingId`. Patients have no BaaS
   person; we send a pseudonymous `pat_000001`. Which identifier should we use?
2. **Wallet error bodies**: the Wallet doc lists 400/500 codes without a body; our mock uses the BaaS error envelope.
3. **Cash IN V2** responses are shown without the `{"result": ...}` envelope (Wallet 3.29); our client accepts both.
4. **Invoice advance fee** (BaaS 6.2.3): the formula is not documented; we store the fee CIH returns.
5. **Token endpoint on Prism**: if the OpenAPI file does not describe it, the client uses a placeholder bearer
   (Prism accepts any).
