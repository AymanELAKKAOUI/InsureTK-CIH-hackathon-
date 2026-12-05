"""Refund arrival -> repayment waterfall (rule 6), instalment plans (rule 7), collection.

All debits go from the patient's wallet to CIH's collection merchant wallet (CIH is the lender).
In production this would use a signed debit authorisation, not an OTP prompt.
"""
from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal

from sqlmodel import Session, select

from app import config, db
from app.clients.base import ApiError
from app.config import settings
from app.models import Advance, CreditLine, Instalment, Patient, Repayment, Sale
from app.services import deps, pricing

log = logging.getLogger("insuretk.repayments")


def _owed(adv: Advance) -> tuple[Decimal, Decimal]:
    return pricing.money(adv.principal - adv.repaid_principal), pricing.money(adv.fee - adv.repaid_fee)


def _patient_for(session: Session, adv: Advance) -> Patient:
    sale = session.get(Sale, adv.sale_id)
    return session.get(Patient, sale.patient_id)


def _collect(session: Session, adv: Advance, amount: Decimal, source: str) -> Repayment:
    """Debit the patient's wallet to CIH_COLLECTION and book principal first, then fee."""
    patient = _patient_for(session, adv)
    principal_due, fee_due = _owed(adv)
    to_principal = min(amount, principal_due)
    to_fee = min(amount - to_principal, fee_due)
    ref = deps.wallet().pay_merchant(patient.wallet_contract_id, patient.phone, settings.cih_collection_phone,
                                     amount, note=f"{config.REPAY_NOTE_PREFIX} {adv.id}")
    adv.repaid_principal = pricing.money(adv.repaid_principal + to_principal)
    adv.repaid_fee = pricing.money(adv.repaid_fee + to_fee)
    line = session.exec(select(CreditLine).where(CreditLine.patient_id == patient.id)).first()
    if line:  # repaid principal frees the credit line again
        line.used = pricing.money(max(Decimal("0"), line.used - to_principal))
        session.add(line)
    rep = Repayment(advance_id=adv.id, amount=pricing.money(amount), to_principal=pricing.money(to_principal),
                    to_fee=pricing.money(to_fee), source=source, wallet_ref=ref, at=db.now(session))
    session.add(rep)
    db.audit(session, "CIH", "REPAYMENT_COLLECTED", f"advance:{adv.id}", amount=str(amount), source=source,
             wallet_ref=ref, note="would use the debit authorisation in production")
    return rep


def create_instalment_plan(session: Session, adv: Advance) -> list[Instalment]:
    principal_due, fee_due = _owed(adv)
    parts = pricing.instalment_schedule(principal_due + fee_due)
    start = db.now(session)
    plan = [Instalment(advance_id=adv.id, seq=i + 1, amount=a,
                       due_at=start + timedelta(days=config.INSTALMENT_PERIOD_DAYS * (i + 1)))
            for i, a in enumerate(parts)]
    for inst in plan:
        session.add(inst)
    adv.status = "IN_INSTALMENTS"
    db.audit(session, "CIH", "INSTALMENT_PLAN_CREATED", f"advance:{adv.id}", months=len(parts),
             amounts=[str(a) for a in parts])
    db.audit(session, "insuretk", "PRIVATE_REMINDER_SENT", f"advance:{adv.id}",
             channel="patient wallet app only (rule 10)")
    return plan


def handle_claim_decision(session: Session, claim_number: str, decision: str, refund_amount: Decimal,
                          wallet_ref: str | None = None, reason_code: str | None = None) -> dict:
    """Called on the CNSS callback. Idempotent: a decision is applied once."""
    adv = session.exec(select(Advance).where(Advance.cnss_claim_number == claim_number)).first()
    if not adv:
        return {"ignored": "unknown claim"}
    if adv.claim_decision:
        return {"ignored": "decision already applied", "advanceId": adv.id}
    decision = decision.upper()
    adv.claim_decision = decision
    adv.claim_reason = reason_code
    adv.refund_amount = pricing.money(refund_amount)
    db.audit(session, "CNSS", "CLAIM_DECIDED", f"advance:{adv.id}", decision=decision,
             refund=str(refund_amount), wallet_ref=wallet_ref, reason=reason_code)

    principal_due, fee_due = _owed(adv)
    w = pricing.repayment_waterfall(refund_amount, principal_due, fee_due)
    result = {"advanceId": adv.id, "decision": decision, "refund": str(adv.refund_amount),
              "toCih": str(w.to_cih), "toPatient": str(w.to_patient), "remaining": str(w.remaining)}
    try:
        if w.to_cih > 0:
            _collect(session, adv, w.to_cih, "REFUND")
        if w.remaining > 0:
            plan = create_instalment_plan(session, adv)
            result["instalments"] = [str(i.amount) for i in plan]
        else:
            adv.status = "REPAID"
            db.audit(session, "CIH", "ADVANCE_REPAID", f"advance:{adv.id}", remainder_to_patient=str(w.to_patient))
    except ApiError as e:
        log.warning("collection failed for advance %s: %s", adv.id, e)
        plan = create_instalment_plan(session, adv)
        result["instalments"] = [str(i.amount) for i in plan]
        result["collectionError"] = e.code
    adv.updated_at = db.now(session)
    session.add(adv)
    session.commit()
    result["status"] = adv.status
    return result


def process_due_instalments(session: Session) -> list[dict]:
    """Debit instalments that are due on the demo clock. A failed debit is MISSED, no penalty (rule 7)."""
    now = db.now(session)
    due = session.exec(select(Instalment).where(Instalment.status == "PENDING", Instalment.due_at <= now)
                       .order_by(Instalment.due_at)).all()
    out = []
    for inst in due:
        adv = session.get(Advance, inst.advance_id)
        try:
            rep = _collect(session, adv, inst.amount, "INSTALMENT")
            inst.status, inst.paid_at, inst.wallet_ref = "PAID", now, rep.wallet_ref
        except ApiError as e:
            inst.status = "MISSED"
            db.audit(session, "insuretk", "PRIVATE_REMINDER_SENT", f"advance:{adv.id}",
                     reason=f"instalment {inst.seq} missed ({e.code})", channel="patient only (rule 10)")
        session.add(inst)
        session.flush()
        remaining = session.exec(select(Instalment).where(Instalment.advance_id == adv.id,
                                                          Instalment.status == "PENDING")).all()
        if not remaining:
            p, f = _owed(adv)
            adv.status = "REPAID" if p + f <= 0 else "DEFAULTED"
            db.audit(session, "CIH", f"ADVANCE_{adv.status}", f"advance:{adv.id}")
        adv.updated_at = now
        session.add(adv)
        out.append({"advanceId": adv.id, "seq": inst.seq, "amount": str(inst.amount), "status": inst.status})
    session.commit()
    return out
