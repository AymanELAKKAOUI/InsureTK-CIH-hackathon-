"""Offline fallback ONLY: example responses copied from 02_CIH_BaaS_Pro_TPE_API_Documentation_v1.0.pdf.

Used when Prism (serving docs/cih/baas-pro-tpe-openapi.yaml) is not reachable and
BAAS_OFFLINE_FALLBACK=true, so the demo still runs. This is NOT an OpenAPI file and does not
replace Prism: Prism also validates our requests against the contract. Run Prism for the real demo.
Section numbers refer to the PDF.
"""

EXAMPLES: dict[tuple[str, str], tuple[int, dict]] = {
    # 4.1.1 SubmitKYB
    ("POST", "/onboarding/kyb"): (201, {"result": {
        "onboardingId": "onb_7F3K2Q9X", "status": "PENDING_KYC",
        "companyChecks": {"iceFormat": "VALID", "registryMatch": "MATCH", "sanctionsScreening": "CLEAR"},
        "nextStep": "SUBMIT_KYC", "createdAt": "2026-12-05T10:15:00Z"}}),
    # 4.1.2 SubmitKYC
    ("POST", "/onboarding/kyc"): (201, {"result": {
        "onboardingId": "onb_7F3K2Q9X", "status": "PENDING_IDENTITY",
        "persons": [{"personId": "per_D1R3CT0R", "role": "DIRIGEANT", "status": "PENDING_IDENTITY_PROOF",
                     "sanctionsScreening": "CLEAR"}],
        "beneficialOwnershipCoverage": 100}}),
    # 4.1.3 VerifyIdentityProof
    ("POST", "/identity/proof"): (200, {"result": {
        "personId": "per_D1R3CT0R", "status": "VERIFIED", "faceMatchScore": 0.94, "livenessCheck": "PASSED",
        "documentCheck": "AUTHENTIC", "verifiedAt": "2026-12-05T10:15:00Z"}}),
    # 4.1.4 SignAgreement
    ("POST", "/onboarding/esign"): (200, {"result": {
        "onboardingId": "onb_7F3K2Q9X", "signatureId": "sig_8HJ2K4", "status": "COMPLETED",
        "signedDocuments": [{"type": "CGU", "version": "2026.1"}, {"type": "CONVENTION_COMPTE", "version": "2026.1"},
                            {"type": "CONDITIONS_TARIFAIRES", "version": "2026.1"}],
        "signedAt": "2026-12-05T10:15:00Z"}}),
    # 4.2.1 CreateAccount
    ("POST", "/accounts"): (201, {"result": {
        "accountId": "acc_9QW2ZK7M", "status": "ACTIVE", "rib": "230780000012345678901234",
        "iban": "MA64230780000012345678901234", "currency": "MAD", "label": "Compte principal Atelier Zellige",
        "merchantId": "mch_ZEL1G3FS", "openedAt": "2026-12-05T10:15:00Z"}}),
    # 4.5.1 CreateWebhookSubscription
    ("POST", "/webhooks/subscriptions"): (201, {"result": {
        "subscriptionId": "whs_3QZ8", "status": "ACTIVE",
        "events": ["payment.status_changed", "payment_link.paid", "transaction.created"],
        "signingSecret": "whsec_sandbox_9f2c4e7a1b", "createdAt": "2026-12-05T10:15:00Z"}}),
    # 5.1.1 CreatePaymentLink
    ("POST", "/payment-links"): (201, {"result": {
        "paymentLinkId": "plk_7Y2N", "status": "ACTIVE", "url": "https://pay.sandbox.test/l/plk_7Y2N",
        "amount": {"value": "3200.00", "currency": "MAD"}, "expiresAt": "2026-12-12T23:59:00Z",
        "createdAt": "2026-12-05T10:15:00Z"}}),
    # 5.1.3 CreateQrCode
    ("POST", "/qr-codes"): (201, {"result": {
        "qrCodeId": "qr_4G8T", "type": "DYNAMIC", "status": "ACTIVE", "payload": "000201010212...SANDBOX...6304A1B2",
        "imagePngBase64": "<base64>", "expiresAt": "2026-12-05T10:30:00Z"}}),
    # 5.3.1 CreateConsent
    ("POST", "/consent"): (201, {"result": {
        "consentId": "cns_5H7J", "status": "GRANTED", "purposes": ["PARTAGE_DONNEES_COMPTE", "SCORING_FINANCEMENT"],
        "grantedAt": "2026-12-05T10:15:00Z", "expiresAt": "2027-06-03T10:15:00Z"}}),
    # 5.3.3 DeleteSubjectData
    ("DELETE", "/subject/{subjectId}/data"): (202, {"result": {
        "requestId": "era_3C6V", "status": "ACCEPTED",
        "erasedCategories": ["COMMUNICATION_COMMERCIALE", "DONNEES_PROTOTYPE"],
        "retainedCategories": [{"category": "OPERATIONS_BANCAIRES", "reason": "OBLIGATION_LEGALE_CONSERVATION"},
                               {"category": "DOSSIER_KYC", "reason": "OBLIGATION_LEGALE_CONSERVATION"}],
        "receivedAt": "2026-12-05T10:15:00Z"}}),
    # 6.1.1 GetCashFlowForecast
    ("GET", "/insights/cash-flow-forecast"): (200, {"result": {
        "accountId": "acc_9QW2ZK7M", "horizonDays": 30, "granularity": "WEEK", "currency": "MAD",
        "startingBalance": "48250.75",
        "points": [
            {"periodStart": "2026-12-07", "expected": "41800.00", "low": "38900.00", "high": "44600.00"},
            {"periodStart": "2026-12-14", "expected": "37250.00", "low": "32100.00", "high": "42300.00"},
            {"periodStart": "2026-12-21", "expected": "29900.00", "low": "22400.00", "high": "36800.00"},
            {"periodStart": "2026-12-28", "expected": "33600.00", "low": "24900.00", "high": "41700.00"}],
        "alerts": [{"type": "TENSION_TRESORERIE", "periodStart": "2026-12-21",
                    "message": "Solde projeté sous le seuil de 30 000 MAD"}],
        "drivers": [{"label": "Salaires 25/12", "amount": "-14800.00"},
                    {"label": "Encaissements récurrents", "amount": "+21500.00"}],
        "generatedAt": "2026-12-05T10:15:00Z"}}),
    # 6.1.2 GetWorkingCapital
    ("GET", "/insights/working-capital"): (200, {"result": {
        "accountId": "acc_9QW2ZK7M", "period": "LAST_6_MONTHS", "dsoDays": 38, "dpoDays": 21,
        "estimatedWorkingCapitalNeed": {"value": "62000.00", "currency": "MAD"},
        "sectorComparison": {"sectorCode": "ARTISANAT", "dsoMedianDays": 31, "dpoMedianDays": 27},
        "recommendations": ["Relancer les factures de plus de 30 jours",
                            "Proposer le paiement par lien à l'émission de la facture"],
        "generatedAt": "2026-12-05T10:15:00Z"}}),
    # 6.2.1 CheckFinancingEligibility
    ("POST", "/financing/eligibility"): (200, {"result": {
        "eligibilityId": "elg_6B2R", "eligible": True, "score": 712, "riskBand": "B",
        "maxAmount": {"value": "40000.00", "currency": "MAD"}, "indicativeAnnualRate": 9.5,
        "rateStatus": "FICTIF_SANDBOX", "validUntil": "2026-12-12T10:15:00Z",
        "reasons": ["Encaissements réguliers sur 6 mois", "Aucun incident de paiement"]}}),
    # 6.2.3 RequestInvoiceAdvance
    ("POST", "/financing/invoice-advance"): (201, {"result": {
        "financingId": "fin_IA22", "product": "AVANCE_FACTURE", "status": "FUNDED",
        "invoiceAmount": {"value": "12000.00", "currency": "MAD"},
        "advancedAmount": {"value": "9600.00", "currency": "MAD"},
        "fees": {"value": "144.00", "currency": "MAD"}, "repaymentTrigger": "PAIEMENT_FACTURE",
        "fundedAt": "2026-12-05T10:15:00Z"}}),
    # 6.3.1 CreateInvoice
    ("POST", "/einvoicing/invoices"): (201, {"result": {
        "invoiceId": "inv_2026_000118", "invoiceNumber": "FAC-2026-118", "status": "ISSUED",
        "totals": {"netAmount": "10000.00", "vatAmount": "2000.00", "grossAmount": "12000.00", "currency": "MAD"},
        "pdfUrl": "https://files.sandbox.test/invoices/inv_2026_000118.pdf", "issuedAt": "2026-12-05T10:15:00Z"}}),
}
