"""Demo-control endpoints (section 7 / 9). Everything here is for the stage demo only."""
from __future__ import annotations

import json
import time
from datetime import timedelta
from decimal import Decimal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from app import db
from app.clients import baas as baas_mod
from app.config import ROOT_DIR, settings
from app.db import get_session
from app.models import Advance, Patient, Pharmacy, Sale
from app.services import advances, deps, onboarding, repayments, sales
from app.webhooks import sign

router = APIRouter(prefix="/demo", tags=["demo"])

# Demo cast (synthetic people)
PHARMACY = {"name": "Pharmacie Al Amal", "phone": "212661000111", "city": "Ifrane"}
# Insurance data matches the mock insurer's synthetic member registry (mocks/cnss/app.py SEED_MEMBERS).
SALMA = {"phone": "212661234567", "first_name": "Salma", "last_name": "Bennani", "topup": Decimal("1000"),
         "insurer": "CNSS", "immatriculation": "112233445", "cin": "AB123456", "birth_date": "1988-04-12"}
YOUSSEF = {"phone": "212662345678", "first_name": "Youssef", "last_name": "Alaoui", "topup": Decimal("3000"),
           "insurer": "CNSS", "immatriculation": "223344556", "cin": "CD234567", "birth_date": "1975-09-30"}
FAMILY = {"phone": "212663456789", "first_name": "Karim", "last_name": "Bennani", "topup": Decimal("500"),
          "insurer": "CNSS", "immatriculation": "334455667", "cin": "EE345678", "birth_date": "1960-01-15"}

# Presets for the onboarding card in Demo control: one success and the three refusal cases.
ONBOARDING_PRESETS = [
    {"label": "Amine · CNSS, wrong CIN", "phone": "212664000001", "firstName": "Amine", "lastName": "Bennani",
     "insurer": "CNSS", "immatriculation": "112233445", "cin": "ZZ999999", "birthDate": "1988-04-12"},
    {"label": "Nadia · CNSS, rights closed", "phone": "212664000002", "firstName": "Nadia", "lastName": "Tazi",
     "insurer": "CNSS", "immatriculation": "445566778", "cin": "FG456789", "birthDate": "1992-06-02"},
    {"label": "Omar · not a CNSS member", "phone": "212664000003", "firstName": "Omar", "lastName": "Idrissi",
     "insurer": "CNSS", "immatriculation": "999000111", "cin": "HH111222", "birthDate": "1985-03-03"},
    {"label": "Leila · non-partner mutuelle", "phone": "212664000004", "firstName": "Leila", "lastName": "Fassi",
     "insurer": "MUTUELLE_B", "immatriculation": "", "cin": "JJ333444", "birthDate": "1990-11-20"},
]

STORIES = {
    "A": {"patient": SALMA, "total": Decimal("800"), "drugClass": "CARDIO_CHRONIC"},
    "B": {"patient": SALMA, "total": Decimal("800"), "drugClass": "CARDIO_CHRONIC"},
    "C": {"patient": YOUSSEF, "total": Decimal("1500"), "drugClass": "BIOTHERAPY"},
}


def _seed_patient(session: Session, cast: dict) -> Patient:
    patient, _ = onboarding.onboard_patient(session, cast["phone"], cast["first_name"], cast["last_name"],
                                            cast["insurer"], cast["immatriculation"], cast["cin"], cast["birth_date"])
    deps.wallet().cash_in_v2(patient.wallet_contract_id, patient.phone, cast["topup"], "Demo top-up")
    db.audit(session, "demo", "WALLET_TOPUP", f"patient:{patient.id}", amount=str(cast["topup"]))
    session.commit()
    return patient


@router.post("/reset")
def reset(session: Session = Depends(get_session)):
    """Wipe our ledger and both mocks, then seed the pharmacy, Salma, Youssef (with history) and Karim."""
    session.close()
    db.reset_db()
    deps.wallet().mock_reset()
    deps.cnss().reset()
    baas_mod.set_prefer(None)
    with Session(db.engine) as s:
        ph = onboarding.onboard_pharmacy(s, PHARMACY["name"], PHARMACY["phone"], PHARMACY["city"])
        salma = _seed_patient(s, SALMA)
        youssef = _seed_patient(s, YOUSSEF)
        _seed_patient(s, FAMILY)
        # Synthetic history for story C: Youssef already bought BIOTHERAPY 3 times in the last 7 days.
        now = db.now(s)
        for i, days_ago in enumerate((6, 4, 2)):
            sale = Sale(pharmacy_id=ph.id, patient_id=youssef.id, total=Decimal("1500"),
                        patient_share=Decimal("1500"), drug_class="BIOTHERAPY", status="PAID", paid=True,
                        seeded=True, created_at=now - timedelta(days=days_ago))
            s.add(sale)
        db.audit(s, "demo", "DEMO_RESET", "", seeded_history="youssef x3 BIOTHERAPY")
        s.commit()
        return {"ok": True, "pharmacyId": ph.id, "patients": {"salma": salma.id, "youssef": youssef.id},
                "baasMode": deps.baas().last_mode}


@router.get("/onboarding-presets")
def onboarding_presets():
    return ONBOARDING_PRESETS


class StoryIn(BaseModel):
    confirm: bool = True


@router.post("/story/{story}")
def run_story(story: str, body: StoryIn | None = None, session: Session = Depends(get_session)):
    """Run the counter part of a story: quote, then (by default) patient confirms. CNSS decides later."""
    story = story.upper()
    if story == "D":
        ph = session.exec(select(Pharmacy)).first()
        if not ph:
            raise HTTPException(409, "Reset the demo first")
        return {"story": "D", **advances.request_invoice_advance(session, ph, Decimal("12000"), "CNSS")}
    if story not in STORIES:
        raise HTTPException(404, "Stories are A, B, C, D")
    cfg = STORIES[story]
    ph = session.exec(select(Pharmacy)).first()
    if not ph:
        raise HTTPException(409, "Reset the demo first")
    q = sales.quote(session, ph.id, cfg["patient"]["phone"], cfg["total"], cfg["drugClass"])
    out = {"story": story, "quote": q}
    if body is None or body.confirm:
        out["confirm"] = sales.confirm(session, q["saleId"])
    return out


class DecideIn(BaseModel):
    decision: str  # ACCEPT | PARTIAL | REJECT
    advanceId: int | None = None
    refundAmount: str | None = None
    reasonCode: str | None = None


@router.post("/cnss/decide")
def cnss_decide(body: DecideIn, session: Session = Depends(get_session)):
    """Ask the mock CNSS to decide a claim. It pays the refund into the wallet, then calls /webhooks/cnss."""
    q = select(Advance).where(Advance.status == "CLAIM_SUBMITTED")
    adv = session.get(Advance, body.advanceId) if body.advanceId else session.exec(q.order_by(Advance.id.desc())).first()
    if not adv or not adv.cnss_claim_number:
        raise HTTPException(404, "No submitted claim to decide")
    decision = body.decision.upper()
    if body.refundAmount is not None:
        amount = Decimal(body.refundAmount)
    elif decision == "ACCEPT":
        amount = adv.expected_refund
    elif decision == "PARTIAL":
        amount = (adv.expected_refund * Decimal("0.5")).quantize(Decimal("0.01"))
    else:
        amount = Decimal("0")
    res = deps.cnss().decide(adv.cnss_claim_number, decision, amount, body.reasonCode)
    return {"advanceId": adv.id, "cnss": res}


class PreferIn(BaseModel):
    value: str | None = None  # e.g. "code=200, example=non_eligible"


@router.post("/prefer")
def set_prefer(body: PreferIn):
    baas_mod.set_prefer(body.value)
    return {"prefer": baas_mod.get_prefer()}


class ClockIn(BaseModel):
    days: float = 30


@router.post("/clock/advance")
def advance_clock(body: ClockIn, session: Session = Depends(get_session)):
    offset = float(db.kv_get(session, "clock_offset_days", "0") or 0) + body.days
    db.kv_set(session, "clock_offset_days", str(offset))
    processed = repayments.process_due_instalments(session)
    return {"clockOffsetDays": offset, "now": db.now(session).isoformat(), "instalmentsProcessed": processed}


class FireIn(BaseModel):
    mode: str = "fresh"  # fresh: sign with the current time | documented: replay the fixed test vector


@router.post("/webhook/fire")
def fire_webhook(body: FireIn):
    """Send docs/cih/webhook-exemple.json to our own /webhooks/cih, signed like CIH would."""
    raw = json.dumps(json.loads((ROOT_DIR / "docs/cih/webhook-exemple.json").read_text(encoding="utf-8")),
                     separators=(",", ":"), ensure_ascii=False).encode()
    t = 1796402462 if body.mode == "documented" else int(time.time())
    header = f"t={t},v1={sign(settings.cih_webhook_secret, t, raw)}"
    r = httpx.post(f"{settings.backend_public_url}/webhooks/cih", content=raw,
                   headers={"Content-Type": "application/json", "X-CIH-Signature": header}, timeout=10)
    return {"status": r.status_code, "response": r.json() if r.content else None, "signature": header,
            "mode": body.mode}


@router.get("/state")
def state(session: Session = Depends(get_session)):
    try:
        wallets = deps.wallet().mock_wallets()
    except Exception:
        wallets = []
    return {"prefer": baas_mod.get_prefer(), "clockOffsetDays": float(db.kv_get(session, "clock_offset_days", "0") or 0),
            "now": db.now(session).isoformat(), "baasMode": deps.baas().last_mode, "wallets": wallets,
            "demoSkipOfferPeriod": settings.demo_skip_offer_period}


@router.get("/audit")
def audit_log(limit: int = 50, session: Session = Depends(get_session)):
    from app.models import AuditEvent

    rows = session.exec(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(limit)).all()
    return [{"id": r.id, "at": r.at.isoformat(), "actor": r.actor, "action": r.action, "ref": r.ref,
             "detail": r.detail} for r in rows]
