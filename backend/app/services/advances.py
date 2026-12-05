"""Advance read models (ops, patient, pharmacy) and Story D invoice advance."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlmodel import Session, select

from app import config, db
from app.clients.base import ApiError, redact_phone
from app.models import Advance, CreditLine, Instalment, InvoiceAdvance, Patient, Pharmacy, Repayment, Sale
from app.services import deps, onboarding, pricing


def advance_view(session: Session, adv: Advance, sale: Sale | None = None) -> dict:
    sale = sale or session.get(Sale, adv.sale_id)
    patient = session.get(Patient, sale.patient_id)
    pharmacy = session.get(Pharmacy, sale.pharmacy_id)
    owed = pricing.money(adv.principal + adv.fee - adv.repaid_principal - adv.repaid_fee)
    insts = session.exec(select(Instalment).where(Instalment.advance_id == adv.id).order_by(Instalment.seq)).all()
    return {
        "id": adv.id, "saleId": sale.id, "lender": adv.lender, "status": adv.status, "decision": adv.decision,
        "principal": str(adv.principal), "fee": str(adv.fee),
        "annualRate": None if adv.annual_rate is None else str(adv.annual_rate), "expectedDays": adv.expected_days,
        "pAccept": adv.p_accept, "anomaly": adv.anomaly, "reasons": adv.reasons,
        "expectedRefund": str(adv.expected_refund),
        "modelExpectedRefund": None if adv.model_expected_refund is None else str(adv.model_expected_refund),
        "expectedLoss": str(pricing.expected_loss(adv.p_accept, adv.principal)),
        "claimNumber": adv.cnss_claim_number, "claimDecision": adv.claim_decision, "claimReason": adv.claim_reason,
        "refundAmount": None if adv.refund_amount is None else str(adv.refund_amount),
        "repaidPrincipal": str(adv.repaid_principal), "repaidFee": str(adv.repaid_fee), "owed": str(owed),
        "total": str(sale.total), "patientShare": str(sale.patient_share), "drugClass": sale.drug_class,
        "saleStatus": sale.status, "seeded": sale.seeded,
        "patient": {"id": patient.id, "firstName": patient.first_name, "phone": redact_phone(patient.phone)},
        "pharmacy": {"id": pharmacy.id, "name": pharmacy.name},
        "instalments": [{"seq": i.seq, "amount": str(i.amount), "dueAt": i.due_at.isoformat(), "status": i.status}
                        for i in insts],
        "createdAt": adv.created_at.isoformat(), "updatedAt": adv.updated_at.isoformat(),
    }


def list_advances(session: Session, include_seeded: bool = False) -> list[dict]:
    rows = session.exec(select(Advance, Sale).where(Advance.sale_id == Sale.id).order_by(Advance.id.desc())).all()
    return [advance_view(session, a, s) for a, s in rows if include_seeded or not s.seeded]


def kpis(session: Session) -> dict:
    rows = session.exec(select(Advance, Sale).where(Advance.sale_id == Sale.id, Sale.seeded == False)).all()  # noqa: E712
    advs = [a for a, _ in rows]
    live = [a for a in advs if a.status in ("DISBURSED", "CLAIM_SUBMITTED", "IN_INSTALMENTS")]
    outstanding = sum((a.principal + a.fee - a.repaid_principal - a.repaid_fee for a in live), Decimal("0"))
    reps = session.exec(select(Repayment)).all()
    seeded_ids = {a.id for a, s in rows if s.seeded}
    reps = [r for r in reps if r.advance_id not in seeded_ids]
    funded = [a for a in advs if a.principal > 0]
    return {
        "lender": config.LENDER,
        "advancesCount": len(funded),
        "disbursedTotal": str(pricing.money(sum((a.principal for a in funded if a.disbursement_ref), Decimal(0)))),
        "outstanding": str(pricing.money(outstanding)),
        "repaidTotal": str(pricing.money(sum((r.amount for r in reps), Decimal(0)))),
        "feesEarnedByCih": str(pricing.money(sum((r.to_fee for r in reps), Decimal(0)))),
        "inInstalments": sum(1 for a in advs if a.status == "IN_INSTALMENTS"),
        "inInstalmentsAmount": str(pricing.money(sum(
            (a.principal + a.fee - a.repaid_principal - a.repaid_fee for a in advs if a.status == "IN_INSTALMENTS"),
            Decimal(0)))),
        "reviewQueue": sum(1 for a in advs if a.status == "REVIEW"),
        "defaulted": sum(1 for a in advs if a.status == "DEFAULTED"),
        "averageScore": round(sum(a.p_accept for a in advs) / len(advs), 4) if advs else None,
        "expectedLossTotal": str(pricing.money(sum((pricing.expected_loss(a.p_accept, a.principal) for a in live),
                                                   Decimal(0)))),
    }


def patient_view(session: Session, patient: Patient) -> dict:
    line = session.exec(select(CreditLine).where(CreditLine.patient_id == patient.id)).first()
    balance = None
    if patient.wallet_contract_id and not patient.deleted:
        try:
            balance = str(deps.wallet().balance(patient.wallet_contract_id))
        except Exception:
            balance = None
    rows = session.exec(select(Advance, Sale).where(Advance.sale_id == Sale.id, Sale.patient_id == patient.id)
                        .order_by(Advance.id.desc())).all()
    reps = session.exec(select(Repayment).where(Repayment.advance_id.in_([a.id for a, _ in rows]))
                        .order_by(Repayment.id.desc())).all() if rows else []
    return {
        "id": patient.id, "firstName": patient.first_name, "phone": redact_phone(patient.phone),
        "walletContractId": patient.wallet_contract_id, "walletBalance": balance, "insurer": patient.insurer,
        "eligibility": patient.eligibility, "eligibilityMessage": onboarding.ELIGIBILITY_MESSAGES.get(patient.eligibility),
        "insurerMemberRef": ("*****" + patient.insurer_member_ref[-4:]) if patient.insurer_member_ref else None,
        "consentId": patient.consent_id, "deleted": patient.deleted,
        "creditLine": None if not line else {
            "status": line.status, "limit": str(line.limit), "used": str(line.used), "lender": line.lender,
            "available": str(max(Decimal(0), line.limit - line.used)) if line.status == "ACTIVE" else "0.00",
            "offeredAt": line.offered_at.isoformat(),
            "activatedAt": line.activated_at.isoformat() if line.activated_at else None},
        "advances": [advance_view(session, a, s) for a, s in rows if not s.seeded],
        "repayments": [{"advanceId": r.advance_id, "amount": str(r.amount), "toPrincipal": str(r.to_principal),
                        "toFee": str(r.to_fee), "source": r.source, "walletRef": r.wallet_ref, "at": r.at.isoformat()}
                       for r in reps],
    }


def pharmacy_dashboard(session: Session, pharmacy: Pharmacy) -> dict:
    """Rule 9: a pharmacy only sees its own sales."""
    start = db.now(session).replace(hour=0, minute=0, second=0, microsecond=0)
    sales = session.exec(select(Sale).where(Sale.pharmacy_id == pharmacy.id, Sale.seeded == False)  # noqa: E712
                         .order_by(Sale.id.desc())).all()
    today = [s for s in sales if s.created_at >= start and s.paid]
    advs = {a.sale_id: a for a in session.exec(select(Advance).where(Advance.sale_id.in_([s.id for s in sales]))).all()} \
        if sales else {}
    received_adv = sum((advs[s.id].principal for s in today if s.id in advs and advs[s.id].disbursement_ref), Decimal(0))
    received_pat = sum((s.patient_share for s in today), Decimal(0))
    forecast, forecast_error = None, None
    try:
        forecast = deps.baas().cash_flow_forecast(pharmacy.baas_account_id, 30)
    except ApiError as e:
        forecast_error = f"{e.code}: {e.message}"
    merchant_balance = None
    try:
        merchant_balance = str(deps.wallet().balance(pharmacy.merchant_contract_id))
    except Exception:
        pass
    invoices = session.exec(select(InvoiceAdvance).where(InvoiceAdvance.pharmacy_id == pharmacy.id)).all()
    return {
        "pharmacy": {"id": pharmacy.id, "name": pharmacy.name, "city": pharmacy.city,
                     "baasAccountId": pharmacy.baas_account_id, "merchantContractId": pharmacy.merchant_contract_id},
        "merchantWalletBalance": merchant_balance,
        "today": {"salesCount": len(today), "salesTotal": str(pricing.money(sum((s.total for s in today), Decimal(0)))),
                  "fromPatients": str(pricing.money(received_pat)), "advancesFromCih": str(pricing.money(received_adv))},
        "sales": [{"id": s.id, "total": str(s.total), "patientShare": str(s.patient_share),
                   "advance": str(advs[s.id].principal) if s.id in advs else "0.00", "drugClass": s.drug_class,
                   "status": s.status, "createdAt": s.created_at.isoformat()} for s in sales[:20]],
        "cashForecast": forecast, "cashForecastError": forecast_error,
        "invoiceAdvances": [{"id": i.id, "insurer": i.insurer, "invoiceNumber": i.invoice_number,
                             "invoiceAmount": str(i.invoice_amount), "advancedAmount": str(i.advanced_amount),
                             "fees": str(i.fees), "status": i.status} for i in invoices],
    }


# Synthetic legal identity of the insurer as invoice buyer (sandbox placeholder, not CNSS's real ICE)
INSURER_BUYERS = {"CNSS": ("CNSS - AMO (sandbox)", "000000000000001"),
                  "MUTUELLE_A": ("Mutuelle A (sandbox)", "000000000000002"),
                  "MUTUELLE_B": ("Mutuelle B (sandbox)", "000000000000003")}


def request_invoice_advance(session: Session, pharmacy: Pharmacy, gross_amount: Decimal,
                            insurer: str = "CNSS") -> dict:
    """Story D, pharmacy mode (tiers payant): e-invoice to the insurer, then CIH invoice advance (80%)."""
    baas = deps.baas()
    buyer, ice = INSURER_BUYERS.get(insurer, INSURER_BUYERS["CNSS"])
    net = pricing.money(gross_amount / Decimal("1.2"))  # sandbox example uses 20% VAT
    today = db.now(session).date()
    inv = baas.create_invoice(pharmacy.baas_account_id, buyer, ice, net, 20, today.isoformat(),
                              (today + timedelta(days=30)).isoformat(), "Médicament coûteux - tiers payant")
    consent = baas.create_consent(f"pha_{pharmacy.id:06d}", proof=f"insuretk-pharmacy-consent|{date.today()}")
    elig = baas.check_financing_eligibility(pharmacy.baas_account_id, gross_amount * Decimal("0.8"),
                                            consent["consentId"], "AVANCE_FACTURE")
    ia = InvoiceAdvance(pharmacy_id=pharmacy.id, insurer=insurer, invoice_id=inv["invoiceId"],
                        invoice_number=inv.get("invoiceNumber"),
                        invoice_amount=pricing.money(gross_amount), eligibility_id=elig["eligibilityId"])
    if not elig.get("eligible"):
        ia.status = "NOT_ELIGIBLE"
        session.add(ia)
        db.audit(session, "CIH", "INVOICE_ADVANCE_NOT_ELIGIBLE", f"pharmacy:{pharmacy.id}", reasons=elig.get("reasons"))
        session.commit()
        return {"status": "NOT_ELIGIBLE", "invoice": inv, "eligibility": elig}
    fin = baas.request_invoice_advance(elig["eligibilityId"], pharmacy.baas_account_id, inv["invoiceId"])
    ia.financing_id = fin["financingId"]
    # Our ledger computes the advance itself; the mock's figures are stored as an acknowledgement.
    ia.advanced_amount = pricing.money(ia.invoice_amount * Decimal(config.INVOICE_ADVANCE_RATE_PERCENT) / 100)
    ia.fees = Decimal(fin["fees"]["value"])  # TODO(CIH-doc 6.2.3): fee formula not documented; mock value used
    ia.status = fin.get("status", "FUNDED")
    session.add(ia)
    db.audit(session, "CIH", "INVOICE_ADVANCE_FUNDED", f"pharmacy:{pharmacy.id}", financing_id=ia.financing_id,
             advanced=str(ia.advanced_amount), fees=str(ia.fees), mock_ack=fin.get("advancedAmount"))
    session.commit()
    session.refresh(ia)
    return {"status": ia.status, "invoice": inv, "eligibility": elig, "financing": fin, "id": ia.id}
