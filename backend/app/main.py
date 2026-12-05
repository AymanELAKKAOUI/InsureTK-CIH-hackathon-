"""InsureTK core API (FastAPI) on :8000.

Run: .venv\\Scripts\\python -m uvicorn app.main:app --app-dir backend --port 8000
"""
from __future__ import annotations

import logging
from decimal import Decimal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app import config, db
from app.clients.base import ApiError
from app.config import ROOT_DIR, settings
from app.db import get_session
from app.demo import router as demo_router
from app.models import Patient, Pharmacy
from app.scoring import model_available, model_metrics, score_claim, warm_up
from app.services import advances, deps, onboarding, sales
from app.webhooks import router as webhook_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

app = FastAPI(title="InsureTK API", version="0.1.0",
              description="Technology layer for pharmacy refund advances. CIH is the lender.")
app.add_middleware(CORSMiddleware, allow_origins=[settings.frontend_origin, "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])
app.include_router(webhook_router)
app.include_router(demo_router)


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    warm_up()  # model load takes several seconds on first call; do it before the demo, not during it


@app.exception_handler(ApiError)
async def _api_error(_: Request, e: ApiError):
    status = e.status if 400 <= e.status < 500 else 502
    return JSONResponse(status_code=status, content={"error": {"service": e.service, "code": e.code,
                                                               "message": e.message}})


@app.get("/health")
def health():
    return {"ok": True, "model": model_available(), "lender": config.LENDER}


@app.get("/config/public")
def public_config():
    return {
        "lender": config.LENDER, "creditLineLimit": str(config.CREDIT_LINE_LIMIT),
        "maxAnnualRate": str(config.MAX_ANNUAL_RATE), "instalmentMonths": config.INSTALMENT_MONTHS,
        "policy": [{"minP": str(b.min_p), "advanceShare": str(b.advance_share), "annualRate": str(b.annual_rate),
                    "decision": b.decision} for b in config.ADVANCE_POLICY],
        "drugClasses": [{"code": k, **v} for k, v in config.DRUG_CLASSES.items()],
        "insurers": list(config.INSURERS), "eligibleInsurers": list(config.ELIGIBLE_INSURERS),
        "preferScenarios": [
            "code=200, example=non_eligible", "code=422, example=facture_non_eligible",
            "code=422, example=historique_insuffisant", "code=403, example=consentement_non_autorise",
            "code=422, example=kyb_refuse", "code=422, example=otp_invalide",
        ],
    }


# --- pharmacies -------------------------------------------------------------
class PharmacyIn(BaseModel):
    name: str
    phone: str = Field(pattern=r"^212\d{9}$")
    city: str = "Ifrane"


@app.post("/pharmacies/onboard")
def onboard_pharmacy(body: PharmacyIn, session: Session = Depends(get_session)):
    ph = onboarding.onboard_pharmacy(session, body.name, body.phone, body.city)
    return {"id": ph.id, "baasAccountId": ph.baas_account_id, "merchantContractId": ph.merchant_contract_id}


@app.get("/pharmacies")
def list_pharmacies(session: Session = Depends(get_session)):
    return [{"id": p.id, "name": p.name, "city": p.city} for p in session.exec(select(Pharmacy)).all()]


def _pharmacy(session: Session, pid: int) -> Pharmacy:
    ph = session.get(Pharmacy, pid)
    if not ph:
        raise HTTPException(404, "Unknown pharmacy")
    return ph


@app.get("/pharmacies/{pid}/dashboard")
def pharmacy_dashboard(pid: int, session: Session = Depends(get_session)):
    return advances.pharmacy_dashboard(session, _pharmacy(session, pid))


class InvoiceAdvanceIn(BaseModel):
    grossAmount: Decimal = Decimal("12000")
    insurer: str = "CNSS"


@app.post("/pharmacies/{pid}/invoice-advance")
def invoice_advance(pid: int, body: InvoiceAdvanceIn, session: Session = Depends(get_session)):
    return advances.request_invoice_advance(session, _pharmacy(session, pid), body.grossAmount, body.insurer)


# --- patients ---------------------------------------------------------------
class PatientIn(BaseModel):
    phone: str = Field(pattern=r"^212\d{9}$")
    firstName: str
    lastName: str = ""
    insurer: str = "CNSS"
    immatriculation: str | None = None  # AMO registration number
    cin: str | None = None  # passed to the insurer for the check, never stored
    birthDate: str | None = None  # YYYY-MM-DD, never stored


@app.post("/patients/onboard")
def onboard_patient(body: PatientIn, session: Session = Depends(get_session)):
    p, line = onboarding.onboard_patient(session, body.phone, body.firstName, body.lastName, body.insurer,
                                         body.immatriculation, body.cin, body.birthDate)
    return {"id": p.id, "firstName": p.first_name, "walletContractId": p.wallet_contract_id, "consentId": p.consent_id,
            "insurer": p.insurer, "eligibility": p.eligibility,
            "eligibilityMessage": onboarding.ELIGIBILITY_MESSAGES.get(p.eligibility),
            "creditLine": None if not line else {"status": line.status, "limit": str(line.limit)}}


@app.get("/patients")
def list_patients(session: Session = Depends(get_session)):
    rows = session.exec(select(Patient).where(Patient.deleted == False)).all()  # noqa: E712
    return [{"id": p.id, "firstName": p.first_name, "phone": p.phone, "eligibility": p.eligibility} for p in rows]


def _patient(session: Session, pid: int) -> Patient:
    p = session.get(Patient, pid)
    if not p:
        raise HTTPException(404, "Unknown patient")
    return p


@app.get("/patients/{pid}")
def patient_detail(pid: int, session: Session = Depends(get_session)):
    return advances.patient_view(session, _patient(session, pid))


@app.post("/patients/{pid}/credit-line/activate")
def activate_line(pid: int, session: Session = Depends(get_session)):
    line = onboarding.activate_credit_line(session, _patient(session, pid).id)
    return {"status": line.status, "activatedAt": line.activated_at}


@app.get("/patients/{pid}/offer")
def offer_terms(pid: int, lang: str = "fr", session: Session = Depends(get_session)):
    """Contract text (French/Arabic placeholders) with the fee and annual rate shown before acceptance."""
    p = _patient(session, pid)
    line = onboarding.credit_line_for(session, p.id)
    lang = "ar" if lang == "ar" else "fr"
    text = (ROOT_DIR / "docs" / "contracts" / f"credit_line_offer_{lang}.md").read_text(encoding="utf-8")
    rates = ", ".join(f"{b.annual_rate * 100:.0f}%" for b in config.ADVANCE_POLICY)
    text = (text.replace("{{LIMIT}}", str(line.limit)).replace("{{RATES}}", rates)
            .replace("{{MAX_RATE}}", f"{config.MAX_ANNUAL_RATE * 100:.0f}%")
            .replace("{{OFFER_DAYS}}", str(config.OFFER_VALIDITY_DAYS))
            .replace("{{MONTHS}}", str(config.INSTALMENT_MONTHS)))
    return {"lang": lang, "status": line.status, "text": text}


@app.delete("/patients/{pid}/data")
def delete_patient_data(pid: int, session: Session = Depends(get_session)):
    return onboarding.delete_patient_data(session, pid)


class FamilyPotIn(BaseModel):
    fromPhone: str = Field(pattern=r"^212\d{9}$")
    amount: Decimal = Field(gt=0)


@app.post("/patients/{pid}/family-pot")
def family_pot(pid: int, body: FamilyPotIn, session: Session = Depends(get_session)):
    """A family member tops up the patient's wallet (WalletToWallet)."""
    p = _patient(session, pid)
    giver = session.exec(select(Patient).where(Patient.phone == body.fromPhone)).first()
    if not giver:
        raise HTTPException(404, "The family member needs a wallet")
    ref = deps.wallet().wallet_to_wallet(giver.wallet_contract_id, giver.phone, p.phone, body.amount,
                                         note=f"Family health pot for {p.first_name}")
    db.audit(session, "family", "FAMILY_POT_TOPUP", f"patient:{p.id}", amount=str(body.amount), wallet_ref=ref)
    session.commit()
    return {"walletRef": ref, "amount": str(body.amount)}


# --- sales ------------------------------------------------------------------
class QuoteIn(BaseModel):
    pharmacyId: int
    patientPhone: str
    total: Decimal = Field(gt=0)
    drugClass: str
    docsComplete: bool = True
    daysSincePrescription: int = Field(default=2, ge=0, le=365)


@app.post("/sales/quote")
def quote(body: QuoteIn, session: Session = Depends(get_session)):
    return sales.quote(session, body.pharmacyId, body.patientPhone, body.total, body.drugClass,
                       body.docsComplete, body.daysSincePrescription)


@app.post("/sales/{sid}/confirm")
def confirm(sid: int, session: Session = Depends(get_session)):
    return sales.confirm(session, sid)


# --- ops (CIH internal view) -------------------------------------------------
@app.get("/ops/advances")
def ops_advances(session: Session = Depends(get_session)):
    return advances.list_advances(session)


@app.get("/ops/advances/{aid}")
def ops_advance(aid: int, session: Session = Depends(get_session)):
    from app.models import Advance

    adv = session.get(Advance, aid)
    if not adv:
        raise HTTPException(404, "Unknown advance")
    return advances.advance_view(session, adv)


@app.get("/ops/kpis")
def ops_kpis(session: Session = Depends(get_session)):
    return advances.kpis(session)


@app.get("/ops/model")
def ops_model():
    return {"available": model_available(), "metrics": model_metrics()}


# --- ML debug -----------------------------------------------------------------
@app.post("/score")
def score(features: dict):
    """Debug endpoint: score a raw feature dict with ml/score.py."""
    return score_claim(features)
