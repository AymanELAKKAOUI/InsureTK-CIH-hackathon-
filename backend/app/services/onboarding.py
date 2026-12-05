"""Pharmacy and patient onboarding, credit line offer/activation (rule 2), data deletion (rule 8)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlmodel import Session, select

from app import config, db
from app.config import settings
from app.models import CreditLine, Patient, Pharmacy, WebhookSubscription
from app.services import deps

WEBHOOK_EVENTS = ["payment_link.paid", "invoice.paid", "financing.status_changed", "transaction.created"]


def onboard_pharmacy(session: Session, name: str, phone: str, city: str = "Ifrane", owner_first: str = "Nadia",
                     owner_last: str = "Pharmacienne", ice: str = "001234567000089", tax_id: str = "40123456",
                     address: str = "Avenue Hassan II") -> Pharmacy:
    """BaaS KYB -> KYC -> identity -> e-sign -> CreateAccount, then wallet merchant, then webhooks."""
    baas, wallet = deps.baas(), deps.wallet()
    kyb = baas.submit_kyb(name, ice, tax_id, city, address)
    onb = kyb["onboardingId"]
    kyc = baas.submit_kyc(onb, owner_first, owner_last, phone)
    person = kyc["persons"][0]["personId"]
    baas.verify_identity(person)
    baas.sign_agreement(onb, person)
    acc = baas.create_account(onb, f"Compte {name}")

    token = wallet.merchant_create(name, phone, owner_last, city)
    contract = wallet.merchant_activate(token)

    ph = Pharmacy(name=name, city=city, baas_onboarding_id=onb, baas_account_id=acc["accountId"],
                  baas_merchant_id=acc.get("merchantId"), merchant_contract_id=contract, merchant_phone=phone)
    session.add(ph)
    session.commit()
    session.refresh(ph)

    sub = baas.create_webhook_subscription(f"{settings.backend_public_url}/webhooks/cih", WEBHOOK_EVENTS)
    session.add(WebhookSubscription(pharmacy_id=ph.id, subscription_id=sub["subscriptionId"],
                                    signing_secret=sub["signingSecret"], events=sub.get("events", WEBHOOK_EVENTS)))
    db.audit(session, "pharmacy", "PHARMACY_ONBOARDED", f"pharmacy:{ph.id}", baas_account=acc["accountId"],
             merchant_contract=contract, baas_mode=baas.last_mode)
    session.commit()
    return ph


ELIGIBILITY_MESSAGES = {
    "VERIFIED": "Member of a partner insurer, rights open",
    "NOT_PARTNER": "Insurer is not an InsureTK partner: no health credit line",
    "NOT_MEMBER": "The insurer does not know this registration number",
    "IDENTITY_MISMATCH": "CIN, last name or birth date do not match the insurer's records",
    "RIGHTS_CLOSED": "Member found, but AMO rights are closed",
    "ALREADY_LINKED": "This insurance membership is already linked to another wallet",
}


def verify_eligibility(session: Session, patient: Patient, insurer: str, immatriculation: str | None,
                       cin: str | None, last_name: str, birth_date: str | None) -> str:
    """Ask the insurer whether this person is a covered member. Consent must already be on file."""
    if not patient.consent_id:
        raise HTTPException(403, "Consent must be recorded before sharing data with the insurer")
    patient.insurer = insurer
    if insurer not in config.ELIGIBLE_INSURERS:
        status = "NOT_PARTNER"
    elif not (immatriculation and cin and birth_date and last_name):
        raise HTTPException(422, "AMO registration number, CIN, last name and birth date are required")
    else:
        res = deps.cnss().verify_member(immatriculation, cin, last_name, birth_date)
        status = ("NOT_MEMBER" if not res.get("found") else "IDENTITY_MISMATCH" if not res.get("identityMatch")
                  else "RIGHTS_CLOSED" if not res.get("active") else "VERIFIED")
        taken = session.exec(select(Patient).where(Patient.insurer_member_ref == res.get("memberRef"),
                                                   Patient.id != patient.id, Patient.deleted == False)).first()  # noqa: E712
        if status in ("VERIFIED", "RIGHTS_CLOSED") and taken:
            status = "ALREADY_LINKED"  # one membership, one wallet: blocks onboarding someone else's insurance
        patient.insurer_member_ref = res.get("memberRef") if status in ("VERIFIED", "RIGHTS_CLOSED") else None
    patient.eligibility, patient.eligibility_checked_at = status, db.now(session)
    session.add(patient)
    db.audit(session, "insuretk", "ELIGIBILITY_CHECKED", f"patient:{patient.id}", insurer=insurer, result=status)
    session.commit()
    return status


def onboard_patient(session: Session, phone: str, first_name: str, last_name: str = "", insurer: str = "CNSS",
                    immatriculation: str | None = None, cin: str | None = None,
                    birth_date: str | None = None) -> tuple[Patient, CreditLine | None]:
    """Wallet precreate + activate, CreateConsent, insurer eligibility check, then a credit line OFFERED
    only for verified members of a partner insurer. Calling again for a patient who failed the check
    re-runs it (e.g. after a typo)."""
    existing = session.exec(select(Patient).where(Patient.phone == phone, Patient.deleted == False)).first()  # noqa: E712
    if existing and existing.eligibility == "VERIFIED":
        raise HTTPException(409, "Patient already onboarded")
    if existing:
        verify_eligibility(session, existing, insurer, immatriculation, cin, last_name, birth_date)
        return existing, _open_line_if_eligible(session, existing)
    wallet, baas = deps.wallet(), deps.baas()
    token = wallet.precreate(phone, first_name, last_name)
    act = wallet.activate(token)

    patient = Patient(phone=phone, first_name=first_name, wallet_contract_id=act["contractId"],
                      wallet_rib=act.get("rib"), insurer=insurer)
    session.add(patient)
    session.commit()
    session.refresh(patient)
    patient.baas_subject_id = f"pat_{patient.id:06d}"
    now = db.now(session)
    consent = baas.create_consent(patient.baas_subject_id, proof=f"insuretk-consent-v1|{now.isoformat()}Z")
    patient.consent_id = consent["consentId"]

    db.audit(session, "patient", "CONSENT_RECORDED", f"patient:{patient.id}", consent_id=consent["consentId"])
    session.commit()
    verify_eligibility(session, patient, insurer, immatriculation, cin, last_name, birth_date)
    return patient, _open_line_if_eligible(session, patient)


def _open_line_if_eligible(session: Session, patient: Patient) -> CreditLine | None:
    if patient.eligibility != "VERIFIED":
        return None
    line = session.exec(select(CreditLine).where(CreditLine.patient_id == patient.id)).first()
    if not line:
        line = CreditLine(patient_id=patient.id, limit=config.CREDIT_LINE_LIMIT, status="OFFERED",
                          offered_at=db.now(session))
        session.add(line)
        db.audit(session, "CIH", "CREDIT_LINE_OFFERED", f"patient:{patient.id}", limit=str(line.limit))
        session.commit()
    if settings.demo_skip_offer_period:
        activate_credit_line(session, patient.id, force=True)
    session.refresh(patient)
    session.refresh(line)
    return line


def credit_line_for(session: Session, patient_id: int) -> CreditLine:
    line = session.exec(select(CreditLine).where(CreditLine.patient_id == patient_id)).first()
    if not line:
        raise HTTPException(404, "No credit line")
    return line


def activate_credit_line(session: Session, patient_id: int, force: bool = False) -> CreditLine:
    """Law 31-08: the offer stays valid 7 days before it can become ACTIVE (skippable in demo)."""
    line = credit_line_for(session, patient_id)
    if line.status == "ACTIVE":
        return line
    now = db.now(session)
    if not force and not settings.demo_skip_offer_period:
        if now < line.offered_at + timedelta(days=config.OFFER_VALIDITY_DAYS):
            raise HTTPException(409, f"Offer period of {config.OFFER_VALIDITY_DAYS} days not over yet")
    line.status, line.activated_at = "ACTIVE", now
    session.add(line)
    db.audit(session, "CIH", "CREDIT_LINE_ACTIVATED", f"patient:{patient_id}",
             skipped_offer_period=bool(force or settings.demo_skip_offer_period))
    session.commit()
    session.refresh(line)
    return line


def available_credit(line: CreditLine) -> Decimal:
    return max(Decimal("0"), line.limit - line.used) if line.status == "ACTIVE" else Decimal("0")


def delete_patient_data(session: Session, patient_id: int) -> dict:
    """Law 09-08 / CNDP: erase what we can; ledger rows are retained (legal obligation) but pseudonymised."""
    p = session.get(Patient, patient_id)
    if not p or p.deleted:
        raise HTTPException(404, "Unknown patient")
    res = deps.baas().delete_subject_data(p.baas_subject_id or f"pat_{p.id:06d}")
    p.phone = f"deleted-{p.id}"
    p.first_name = ""
    p.deleted = True
    p.consent_id = None
    session.add(p)
    line = session.exec(select(CreditLine).where(CreditLine.patient_id == p.id)).first()
    if line:
        line.status = "SUSPENDED"
        session.add(line)
    db.audit(session, "patient", "SUBJECT_DATA_DELETED", f"patient:{p.id}", baas_request=res.get("requestId"))
    session.commit()
    return res
