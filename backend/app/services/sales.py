"""Quote and confirm a pharmacy sale (section 7)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlmodel import Session, select

from app import config, db
from app.clients.base import redact_phone
from app.models import Advance, Patient, Pharmacy, Sale
from app.scoring import score_claim
from app.services import deps, onboarding, pricing


def _patient_by_phone(session: Session, phone: str) -> Patient:
    p = session.exec(select(Patient).where(Patient.phone == phone, Patient.deleted == False)).first()  # noqa: E712
    if not p:
        raise HTTPException(404, "Unknown patient: onboard them first")
    return p


def patient_history(session: Session, patient_id: int, drug_class: str) -> dict:
    """Features we can derive from our own ledger (each pharmacy sees only its own sales in the UI;
    this per-patient history stays internal to the scoring, rule 9)."""
    advs = session.exec(select(Advance, Sale).where(Advance.sale_id == Sale.id, Sale.patient_id == patient_id)).all()
    prior_claims = sum(1 for a, _ in advs if a.claim_decision)
    prior_rejections = sum(1 for a, _ in advs if a.claim_decision == "REJECT")
    since = db.now(session) - timedelta(days=config.ANOMALY_WINDOW_DAYS)
    same_class_7d = len(session.exec(select(Sale).where(
        Sale.patient_id == patient_id, Sale.drug_class == drug_class, Sale.paid == True,  # noqa: E712
        Sale.created_at >= since)).all())
    return {"patient_prior_claims": prior_claims, "patient_prior_rejections": prior_rejections,
            "same_class_7d": same_class_7d}


def quote(session: Session, pharmacy_id: int, patient_phone: str, total: Decimal, drug_class: str,
          docs_complete: bool = True, days_since_prescription: int = 2, reference_price: Decimal | None = None) -> dict:
    if drug_class not in config.DRUG_CLASSES:
        raise HTTPException(422, f"Unknown drug class {drug_class}")
    if total <= 0:
        raise HTTPException(422, "total must be > 0")
    pharmacy = session.get(Pharmacy, pharmacy_id)
    if not pharmacy:
        raise HTTPException(404, "Unknown pharmacy")
    patient = _patient_by_phone(session, patient_phone)
    if not patient.consent_id:
        raise HTTPException(403, "No consent on file: CreateConsent must be recorded before scoring")
    if patient.eligibility != "VERIFIED" or not patient.insurer_member_ref:
        raise HTTPException(403, "Not covered by a partner insurer: no advance, the patient pays full price as usual ("
                            + onboarding.ELIGIBILITY_MESSAGES.get(patient.eligibility, patient.eligibility) + ")")
    line = onboarding.credit_line_for(session, patient.id)

    # Layer 2: rights are re-checked with the insurer at every sale (they can close at any time).
    coverage = deps.cnss().coverage_check(patient.insurer_member_ref)
    now = db.now(session)
    features = {
        "drug_class": drug_class, "price": float(total),
        "reference_price": float(reference_price or total), "coverage_active": coverage.get("active", False),
        "docs_complete": docs_complete, "days_since_prescription": days_since_prescription,
        "pharmacy_id": pharmacy.id, "insurer": patient.insurer, "month": now.month,
        **patient_history(session, patient.id, drug_class),
    }
    score = score_claim(features)

    # Expected refund = the (mock) insurer's tariff for this class. The regression model's estimate
    # is kept alongside for comparison and drift monitoring.
    rate = Decimal(config.DRUG_CLASSES[drug_class]["refund_rate"])
    ref_price = Decimal(reference_price or total)
    tariff_refund = pricing.money(rate * min(Decimal(total), ref_price)) if coverage.get("active") else Decimal("0")

    q = pricing.build_quote(total=Decimal(total), expected_refund=tariff_refund, p_accept=score["p_accept"],
                            expected_days=score["expected_days"], anomaly=score["anomaly"],
                            available_credit=onboarding.available_credit(line))
    reason = q.reason
    if line.status != "ACTIVE":
        reason = f"Credit line {line.status}: no advance"

    sale = Sale(pharmacy_id=pharmacy.id, patient_id=patient.id, total=q.total, patient_share=q.patient_share,
                drug_class=drug_class, docs_complete=docs_complete, prescription_days=days_since_prescription,
                status="REVIEW" if q.decision == "REVIEW" else "QUOTED", created_at=now)
    session.add(sale)
    session.commit()
    session.refresh(sale)
    adv = Advance(sale_id=sale.id, principal=q.advance, fee=q.fee, annual_rate=q.annual_rate,
                  expected_days=q.expected_days, expected_refund=q.expected_refund,
                  model_expected_refund=pricing.money(score["expected_refund"]), p_accept=score["p_accept"],
                  anomaly=score["anomaly"], decision=q.decision, reasons=score["reasons"],
                  status="REVIEW" if q.decision == "REVIEW" else "QUOTED", created_at=now, updated_at=now)
    session.add(adv)
    db.audit(session, "insuretk", "SALE_QUOTED", f"sale:{sale.id}", decision=q.decision,
             p_accept=score["p_accept"], advance=str(q.advance), fee=str(q.fee), anomaly=score["anomaly"])
    session.commit()
    session.refresh(adv)
    return quote_view(sale, adv, patient, line, reason, coverage, score)


def quote_view(sale: Sale, adv: Advance, patient: Patient, line, reason: str = "", coverage=None, score=None) -> dict:
    return {
        "saleId": sale.id, "advanceId": adv.id, "status": sale.status, "decision": adv.decision,
        "total": str(sale.total), "patientShare": str(sale.patient_share), "advance": str(adv.principal),
        "fee": str(adv.fee), "annualRate": None if adv.annual_rate is None else str(adv.annual_rate),
        "expectedDays": adv.expected_days, "totalToRepay": str(pricing.money(adv.principal + adv.fee)),
        "expectedRefund": str(adv.expected_refund), "modelExpectedRefund": str(adv.model_expected_refund),
        "pAccept": adv.p_accept, "anomaly": adv.anomaly, "reasons": adv.reasons, "reason": reason,
        "lender": config.LENDER, "drugClass": sale.drug_class,
        "patient": {"id": patient.id, "firstName": patient.first_name, "phone": redact_phone(patient.phone)},
        "creditLine": {"status": line.status, "limit": str(line.limit), "used": str(line.used)},
        "coverage": coverage, "modelVersion": (score or {}).get("model"),
    }


def confirm(session: Session, sale_id: int) -> dict:
    """Patient accepts: QR for the patient's share, wallet-to-merchant payment, CIH disbursement, claim."""
    sale = session.get(Sale, sale_id)
    if not sale:
        raise HTTPException(404, "Unknown sale")
    if sale.paid or sale.status not in ("QUOTED", "REVIEW"):
        raise HTTPException(409, f"Sale already {sale.status}")
    adv = session.exec(select(Advance).where(Advance.sale_id == sale.id)).one()
    patient, pharmacy = session.get(Patient, sale.patient_id), session.get(Pharmacy, sale.pharmacy_id)
    wallet = deps.wallet()
    timeline = []

    qr = wallet.qr_dynamic(pharmacy.merchant_phone, pharmacy.merchant_contract_id, sale.patient_share)
    sale.qr_token = qr.get("token")
    timeline.append({"step": "QR_GENERATED", "amount": str(sale.patient_share), "ref": sale.qr_token})

    pay_ref = wallet.pay_merchant(patient.wallet_contract_id, patient.phone, pharmacy.merchant_phone,
                                  sale.patient_share, note=f"INSURETK_SALE {sale.id}", qr_code=qr.get("binaryContent"))
    sale.patient_payment_ref, sale.paid = pay_ref, True
    timeline.append({"step": "PATIENT_PAID_SHARE", "amount": str(sale.patient_share), "ref": pay_ref})
    db.audit(session, "patient", "PATIENT_SHARE_PAID", f"sale:{sale.id}", amount=str(sale.patient_share),
             wallet_ref=pay_ref)

    now = db.now(session)
    if adv.principal > 0:
        line = onboarding.credit_line_for(session, patient.id)
        if onboarding.available_credit(line) < adv.principal:
            raise HTTPException(409, "Credit line no longer covers this advance")
        disb = wallet.merchant_cash_in(pharmacy.merchant_contract_id, adv.principal)
        adv.disbursement_ref, adv.status = disb, "DISBURSED"
        line.used = pricing.money(line.used + adv.principal)
        session.add(line)
        timeline.append({"step": "CIH_DISBURSED_ADVANCE", "amount": str(adv.principal), "ref": disb})
        db.audit(session, "CIH", "ADVANCE_DISBURSED", f"advance:{adv.id}", amount=str(adv.principal), wallet_ref=disb)

        prescribed = (sale.created_at - timedelta(days=sale.prescription_days)).date().isoformat()
        claim = deps.cnss().submit_claim(f"ITK-{sale.id:06d}", patient.insurer_member_ref, sale.drug_class, sale.total,
                                         patient.wallet_contract_id, patient.phone, prescribed, sale.docs_complete,
                                         f"PHA-{pharmacy.id:06d}", pharmacy.name)
        adv.cnss_claim_number, adv.status = claim["claimNumber"], "CLAIM_SUBMITTED"
        timeline.append({"step": "CLAIM_SUBMITTED", "ref": claim["claimNumber"]})
        db.audit(session, "insuretk", "CLAIM_SUBMITTED", f"advance:{adv.id}", claim_number=claim["claimNumber"])
        sale.status = "PAID"
    else:
        timeline.append({"step": "NO_ADVANCE", "detail": "Held for review: patient paid full price"})
    adv.updated_at = now
    session.add(sale)
    session.add(adv)
    db.audit(session, "insuretk", "SALE_CONFIRMED", f"sale:{sale.id}", status=sale.status)
    session.commit()
    return {"saleId": sale.id, "status": sale.status, "advanceStatus": adv.status, "claimNumber": adv.cnss_claim_number,
            "qr": {"base64Png": qr.get("base64Content"), "payload": qr.get("binaryContent")},
            "pharmacyReceived": str(pricing.money(sale.patient_share + adv.principal)), "timeline": timeline}
