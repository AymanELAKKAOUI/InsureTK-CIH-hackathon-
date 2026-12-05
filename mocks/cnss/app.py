"""SIMULATED insurer back-office (our own mock of a CNSS / AMO claims system) on :4030.

There is no public CNSS API. This mock stands in for the insurer so the demo can run end to end:
member registry, claim intake, automatic adjudication checks, tariff calculation, agent decisions
with reason codes, and a payment run that credits the insured's CIH wallet (Cash IN V2).

The insurer only sees what an insurer would: the claim (member, pharmacy, drug class, price,
prescription). It never sees CIH's advance, fee or credit line. Tariffs and rules below are
SYNTHETIC sandbox values, not real AMO tariffs or rules.

Run: .venv\\Scripts\\python -m uvicorn mocks.cnss.app:app --port 4030
"""
from __future__ import annotations

import logging
import os
import random
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

log = logging.getLogger("cnss-mock")
logging.basicConfig(level=logging.INFO, format="%(asctime)s cnss-mock %(message)s")

WALLET_BASE_URL = os.getenv("WALLET_BASE_URL", "http://127.0.0.1:4020")
WALLET_TOKEN_URL = os.getenv("WALLET_TOKEN_URL", f"{WALLET_BASE_URL}/invoke/pub.apigateway.oauth2/getAccessToken")
CALLBACK_URL = os.getenv("CNSS_CALLBACK_URL", "http://127.0.0.1:8000/webhooks/cnss")

app = FastAPI(title="Mock CNSS insurer back-office - SIMULATED", version="0.2")

# Synthetic "reference tariff": share of min(price, reference price) refunded, by drug class.
# Kept in sync with backend/app/config.py DRUG_CLASSES (a test checks it).
TARIFF_RATES: dict[str, Decimal] = {
    "CARDIO_CHRONIC": Decimal("0.70"), "DIABETES_ORAL": Decimal("0.70"), "INSULIN": Decimal("0.80"),
    "RESPIRATORY_CHRONIC": Decimal("0.70"), "PSYCHIATRY": Decimal("0.70"), "ONCOLOGY_ORAL": Decimal("0.90"),
    "BIOTHERAPY": Decimal("0.90"), "HEPATITIS": Decimal("0.90"), "ANTIBIOTIC": Decimal("0.70"),
    "ANALGESIC": Decimal("0.50"), "GASTRO": Decimal("0.60"), "DERMATOLOGY": Decimal("0.50"),
}
MAX_PRESCRIPTION_AGE_DAYS = 90  # sandbox rule
DUPLICATE_WINDOW_DAYS = 2  # sandbox rule

REASONS = {
    "DROITS_FERMES": "Droits AMO fermés à la date des soins",
    "PIECES_MANQUANTES": "Ordonnance ou feuille de soins incomplète",
    "HORS_DELAI": "Ordonnance trop ancienne (plus de 90 jours)",
    "DOUBLON": "Dossier identique déjà remboursé",
    "NON_REMBOURSABLE": "Classe thérapeutique non remboursable",
    "BASE_PLAFONNEE": "Remboursement limité à la base de remboursement",
    "NON_AFFILIE": "Assuré inconnu de la caisse",
    "AUTRE": "Autre motif (voir commentaire)",
}

# SYNTHETIC member registry (people invented for the demo). Key = immatriculation, which is also the
# patientRef InsureTK uses once a member is verified.
SEED_MEMBERS = [
    {"immatriculation": "112233445", "cin": "AB123456", "lastName": "Bennani", "firstName": "Salma", "birthDate": "1988-04-12"},
    {"immatriculation": "223344556", "cin": "CD234567", "lastName": "Alaoui", "firstName": "Youssef", "birthDate": "1975-09-30"},
    {"immatriculation": "334455667", "cin": "EE345678", "lastName": "Bennani", "firstName": "Karim", "birthDate": "1960-01-15"},
    {"immatriculation": "445566778", "cin": "FG456789", "lastName": "Tazi", "firstName": "Nadia", "birthDate": "1992-06-02",
     "status": "CLOSED", "closedReason": "Période de cotisation insuffisante"},
]

MEMBERS: dict[str, dict] = {}  # immatriculation -> member
CLAIMS: dict[str, dict] = {}  # claimNumber -> claim
PAYMENT_RUNS: list[dict] = []


def now() -> datetime:
    return datetime.now(timezone.utc)


def money(v) -> Decimal:
    return Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def seed_members() -> None:
    MEMBERS.clear()
    for i, m in enumerate(SEED_MEMBERS):
        MEMBERS[m["immatriculation"]] = {
            "patientRef": m["immatriculation"], "immatriculation": m["immatriculation"], "cin": m["cin"],
            "lastName": m["lastName"], "firstName": m["firstName"], "birthDate": m["birthDate"], "regime": "AMO",
            "status": m.get("status", "ACTIVE"), "closedReason": m.get("closedReason"),
            "since": (now() - timedelta(days=700 + 400 * i)).date().isoformat(),
        }


def member_for(patient_ref: str) -> dict | None:
    """No auto-enrolment: someone the insurer doesn't know is simply not covered."""
    return MEMBERS.get(patient_ref)


def member_public(m: dict) -> dict:
    return {k: m[k] for k in ("patientRef", "immatriculation", "firstName", "lastName", "regime", "status",
                              "since", "closedReason")}


seed_members()


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class CoverageIn(BaseModel):
    patientRef: str


class VerifyIn(BaseModel):
    immatriculation: str
    cin: str
    lastName: str
    birthDate: str  # YYYY-MM-DD


class Item(BaseModel):
    drugClass: str
    price: str
    referencePrice: str | None = None
    quantity: int = 1


class ClaimIn(BaseModel):
    claimId: str
    patientRef: str
    items: list[Item]
    prescriptionDate: str | None = None  # YYYY-MM-DD
    docsComplete: bool = True
    pharmacyRef: str | None = None
    pharmacyName: str | None = None
    # Where the insurer pays the refund: the insured's registered CIH wallet (our mock's own fields).
    payoutContractId: str | None = None
    payoutPhone: str | None = None


class ReviewIn(BaseModel):
    decision: str  # ACCEPT | PARTIAL | REJECT
    refundAmount: str | None = None
    reasonCode: str | None = None
    comment: str | None = None
    agent: str = "agent.cnss"


class DecideIn(BaseModel):  # demo shortcut: review + pay at once
    decision: str
    refundAmount: str | None = None
    reasonCode: str | None = None


class MemberStatusIn(BaseModel):
    status: str  # ACTIVE | CLOSED
    reason: str | None = None


# ---------------------------------------------------------------------------
# Adjudication
# ---------------------------------------------------------------------------
def adjudicate(claim: dict) -> dict:
    """Automatic checks + tariff. The agent sees the suggestion and makes the decision."""
    member = member_for(claim["patientRef"])
    checks = []

    ok = member is not None and member["status"] == "ACTIVE"
    checks.append({"code": "COVERAGE", "label": "Assuré connu, droits AMO ouverts", "ok": ok,
                   "reason": None if ok else ("NON_AFFILIE" if member is None else "DROITS_FERMES")})

    ok = bool(claim["docsComplete"])
    checks.append({"code": "DOCUMENTS", "label": "Ordonnance et feuille de soins complètes", "ok": ok,
                   "reason": None if ok else "PIECES_MANQUANTES"})

    age = None
    if claim.get("prescriptionDate"):
        age = (now().date() - datetime.fromisoformat(claim["prescriptionDate"]).date()).days
    ok = age is None or age <= MAX_PRESCRIPTION_AGE_DAYS
    checks.append({"code": "DELAY", "label": f"Ordonnance de moins de {MAX_PRESCRIPTION_AGE_DAYS} jours"
                   + (f" ({age} j)" if age is not None else ""), "ok": ok, "reason": None if ok else "HORS_DELAI"})

    classes = {i["drugClass"] for i in claim["items"]}
    ok = all(c in TARIFF_RATES for c in classes)
    checks.append({"code": "REIMBURSABLE", "label": "Classe thérapeutique remboursable", "ok": ok,
                   "reason": None if ok else "NON_REMBOURSABLE"})

    since = datetime.fromisoformat(claim["receivedAt"]) - timedelta(days=DUPLICATE_WINDOW_DAYS)
    dup = next((c for c in CLAIMS.values() if c["claimNumber"] != claim["claimNumber"]
                and c["patientRef"] == claim["patientRef"] and c["status"] in ("APPROVED", "PAID")
                and datetime.fromisoformat(c["receivedAt"]) >= since
                and [(i["drugClass"], i["price"]) for i in c["items"]] == [(i["drugClass"], i["price"]) for i in claim["items"]]),
               None)
    checks.append({"code": "DUPLICATE", "label": "Pas de dossier identique déjà remboursé", "ok": dup is None,
                   "reason": None if dup is None else "DOUBLON", "detail": dup["claimNumber"] if dup else None})

    lines, base_total, tariff_total = [], Decimal(0), Decimal(0)
    for i in claim["items"]:
        price = money(i["price"]) * i.get("quantity", 1)
        ref = money(i.get("referencePrice") or i["price"]) * i.get("quantity", 1)
        rate = TARIFF_RATES.get(i["drugClass"], Decimal(0))
        base = min(price, ref)
        refund = money(base * rate)
        base_total += base
        tariff_total += refund
        lines.append({"drugClass": i["drugClass"], "price": str(price), "baseRemboursement": str(money(base)),
                      "rate": str(rate), "refund": str(refund)})

    failing = [c for c in checks if not c["ok"]]
    suggestion = {"decision": "REJECT", "refundAmount": "0.00", "reasonCode": failing[0]["reason"]} if failing \
        else {"decision": "ACCEPT", "refundAmount": str(money(tariff_total)), "reasonCode": None}
    return {"member": member, "checks": checks, "tariff": {"lines": lines, "base": str(money(base_total)),
                                                            "refund": str(money(tariff_total))},
            "suggestion": suggestion}


def claim_view(c: dict) -> dict:
    adj = adjudicate(c)
    m = adj["member"] or {"immatriculation": c["patientRef"], "regime": None, "status": "UNKNOWN"}
    return {**{k: v for k, v in c.items() if k not in ("payoutContractId", "payoutPhone")},
            "member": {"immatriculation": m["immatriculation"], "regime": m["regime"], "status": m["status"]},
            "checks": adj["checks"], "tariff": adj["tariff"], "suggestion": adj["suggestion"],
            "payoutAccount": "Wallet CIH ****" + (c.get("payoutContractId") or "")[-4:] if c.get("payoutContractId") else None,
            "reasonLabel": REASONS.get(c.get("reasonCode") or "", None)}


# ---------------------------------------------------------------------------
# Wallet payment + callback to InsureTK
# ---------------------------------------------------------------------------
async def _wallet_token(client: httpx.AsyncClient) -> str:
    r = await client.post(WALLET_TOKEN_URL, data={"grant_type": "client_credentials", "client_id": "cnss-mock",
                                                  "client_secret": "cnss-mock", "scope": "WalletScope"})
    r.raise_for_status()
    return r.json()["access_token"]


async def _pay(claim: dict) -> str:
    """Credit the insured's wallet with Cash IN V2 (simulation then confirmation)."""
    amount = Decimal(claim["refundAmount"])
    async with httpx.AsyncClient(timeout=10) as client:
        h = {"Authorization": f"Bearer {await _wallet_token(client)}"}
        sim = await client.post(f"{WALLET_BASE_URL}/2.0/transfer/cash/in/simulation", headers=h, json={
            "contractId": claim.get("payoutContractId"), "level": "1", "phoneNumber": claim.get("payoutPhone"),
            "amount": f"{amount:.2f}", "clientNote": f"Remboursement AMO {claim['claimNumber']}", "fees": "0.00"})
        sim.raise_for_status()
        conf = await client.post(f"{WALLET_BASE_URL}/2.0/transfer/cash/in/confirmation", headers=h,
                                 json={"amount": f"{amount:.2f}", "token": sim.json()["token"], "fees": "0.00"})
        conf.raise_for_status()
        return conf.json()["transactionReference"]


async def _notify(claim: dict) -> None:
    """Tell the pharmacy-side system (InsureTK) the outcome: on rejection, or once the refund is paid."""
    payload = {"claimNumber": claim["claimNumber"], "claimId": claim["claimId"], "decision": claim["decision"],
               "refundAmount": claim.get("refundAmount") or "0.00", "walletReference": claim.get("walletReference"),
               "reasonCode": claim.get("reasonCode")}
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            r = await client.post(CALLBACK_URL, json=payload)
            claim["notifiedAt"] = now().isoformat()
            log.info("callback %s -> %s", CALLBACK_URL, r.status_code)
        except httpx.HTTPError as e:
            log.warning("callback failed: %s", e)


def _review(claim: dict, body: ReviewIn | DecideIn, agent: str) -> None:
    if claim["status"] not in ("RECEIVED", "IN_REVIEW"):
        raise HTTPException(409, f"Claim already {claim['status']}")
    decision = body.decision.upper()
    if decision not in ("ACCEPT", "PARTIAL", "REJECT"):
        raise HTTPException(422, "decision must be ACCEPT, PARTIAL or REJECT")
    adj = adjudicate(claim)
    tariff = Decimal(adj["tariff"]["refund"])
    if decision == "REJECT":
        amount = Decimal(0)
        reason = body.reasonCode or adj["suggestion"]["reasonCode"] or "AUTRE"
    else:
        amount = money(body.refundAmount) if body.refundAmount not in (None, "") else tariff
        if amount <= 0:
            raise HTTPException(422, "refundAmount must be > 0 to accept")
        if decision == "ACCEPT" and amount != tariff:
            decision = "PARTIAL"
        reason = body.reasonCode or ("BASE_PLAFONNEE" if decision == "PARTIAL" else None)
    if reason and reason not in REASONS:
        raise HTTPException(422, f"unknown reasonCode {reason}")
    claim.update(decision=decision, refundAmount=f"{amount:.2f}", reasonCode=reason,
                 comment=getattr(body, "comment", None), agent=agent, decidedAt=now().isoformat(),
                 status="REJECTED" if decision == "REJECT" else "APPROVED")
    claim["history"].append({"at": claim["decidedAt"], "event": claim["status"], "by": agent,
                             "detail": f"{decision} {claim['refundAmount']} MAD" + (f" · {reason}" if reason else "")})


async def _pay_claim(claim: dict, run_id: str | None = None) -> None:
    claim["walletReference"] = await _pay(claim)
    claim.update(status="PAID", paidAt=now().isoformat(), paymentRun=run_id)
    claim["history"].append({"at": claim["paidAt"], "event": "PAID", "by": "systeme.paiement",
                             "detail": f"Virement wallet {claim['walletReference']}"})
    await _notify(claim)


# ---------------------------------------------------------------------------
# Intake API (called by InsureTK)
# ---------------------------------------------------------------------------
@app.post("/coverage/check")
def coverage_check(body: CoverageIn):
    m = member_for(body.patientRef)
    if not m:
        return {"active": False, "regime": None, "found": False}
    return {"active": m["status"] == "ACTIVE", "regime": m["regime"], "found": True}


@app.post("/members/verify")
def verify_member(body: VerifyIn):
    """Eligibility check at onboarding (done with the patient's consent). Answers yes/no only: it never
    returns the member's identity data to the caller."""
    m = MEMBERS.get(body.immatriculation.strip())
    if not m:
        return {"found": False, "identityMatch": False, "active": False, "regime": None, "memberRef": None}
    match = (m["cin"].upper() == body.cin.strip().upper() and m["lastName"].lower() == body.lastName.strip().lower()
             and m["birthDate"] == body.birthDate)
    log.info("member verify %s -> match=%s", body.immatriculation[-3:].rjust(9, "*"), match)
    return {"found": True, "identityMatch": match, "active": match and m["status"] == "ACTIVE",
            "regime": m["regime"] if match else None, "memberRef": m["immatriculation"] if match else None}


@app.post("/claims")
def submit_claim(body: ClaimIn):
    number = f"CNSS-{now():%Y%m%d}-{random.randint(100000, 999999)}"
    at = now().isoformat()
    CLAIMS[number] = {**body.model_dump(), "claimNumber": number, "status": "RECEIVED", "receivedAt": at,
                      "decision": None, "refundAmount": None, "reasonCode": None, "walletReference": None,
                      "history": [{"at": at, "event": "RECEIVED", "by": "teletransmission",
                                   "detail": body.pharmacyName or body.pharmacyRef or ""}]}
    log.info("claim %s received for %s (%d items)", number, body.claimId, len(body.items))
    return {"claimNumber": number, "status": "RECEIVED"}


# ---------------------------------------------------------------------------
# Back-office API (used by the insurer portal)
# ---------------------------------------------------------------------------
@app.get("/backoffice/claims")
def list_claims(status: str | None = None):
    rows = [claim_view(c) for c in CLAIMS.values() if not status or c["status"] == status]
    return sorted(rows, key=lambda c: c["receivedAt"], reverse=True)


@app.get("/claims/{claim_number}")
@app.get("/backoffice/claims/{claim_number}")
def get_claim(claim_number: str):
    c = CLAIMS.get(claim_number)
    if not c:
        raise HTTPException(404, "unknown claim")
    return claim_view(c)


@app.post("/backoffice/claims/{claim_number}/open")
def open_claim(claim_number: str, agent: str = "agent.cnss"):
    c = CLAIMS.get(claim_number)
    if not c:
        raise HTTPException(404, "unknown claim")
    if c["status"] == "RECEIVED":
        c["status"] = "IN_REVIEW"
        c["history"].append({"at": now().isoformat(), "event": "IN_REVIEW", "by": agent, "detail": ""})
    return claim_view(c)


@app.post("/backoffice/claims/{claim_number}/review")
async def review_claim(claim_number: str, body: ReviewIn):
    c = CLAIMS.get(claim_number)
    if not c:
        raise HTTPException(404, "unknown claim")
    _review(c, body, body.agent)
    if c["status"] == "REJECTED":
        await _notify(c)  # rejection is notified at once; approvals wait for the payment run
    return claim_view(c)


@app.post("/backoffice/payment-runs")
async def payment_run():
    """Pay every APPROVED claim in one batch (as an insurer's daily refund run would)."""
    run_id = f"RUN-{now():%Y%m%d-%H%M%S}"
    approved = [c for c in CLAIMS.values() if c["status"] == "APPROVED"]
    paid, failed = [], []
    for c in approved:
        try:
            await _pay_claim(c, run_id)
            paid.append(c["claimNumber"])
        except httpx.HTTPError as e:
            failed.append({"claimNumber": c["claimNumber"], "error": str(e)})
    total = sum((Decimal(CLAIMS[n]["refundAmount"]) for n in paid), Decimal(0))
    run = {"runId": run_id, "at": now().isoformat(), "count": len(paid), "total": f"{total:.2f}", "paid": paid,
           "failed": failed}
    PAYMENT_RUNS.insert(0, run)
    return run


@app.get("/backoffice/payment-runs")
def list_payment_runs():
    return PAYMENT_RUNS


@app.get("/backoffice/stats")
def stats():
    cs = list(CLAIMS.values())
    decided = [c for c in cs if c.get("decidedAt")]
    days = [(datetime.fromisoformat(c["decidedAt"]) - datetime.fromisoformat(c["receivedAt"])).total_seconds() / 86400
            for c in decided]
    by = lambda s: [c for c in cs if c["status"] == s]  # noqa: E731
    return {
        "received": len(cs), "toReview": len(by("RECEIVED")) + len(by("IN_REVIEW")),
        "awaitingPayment": len(by("APPROVED")),
        "awaitingPaymentAmount": f"{sum((Decimal(c['refundAmount']) for c in by('APPROVED')), Decimal(0)):.2f}",
        "paid": len(by("PAID")), "paidAmount": f"{sum((Decimal(c['refundAmount']) for c in by('PAID')), Decimal(0)):.2f}",
        "rejected": len(by("REJECTED")),
        "rejectionRate": round(len(by("REJECTED")) / len(decided), 3) if decided else None,
        "avgDecisionHours": round(sum(days) / len(days) * 24, 2) if days else None,
    }


@app.get("/backoffice/members")
def list_members():
    return [member_public(m) for m in MEMBERS.values()]


@app.post("/backoffice/members/{patient_ref}/status")
def set_member_status(patient_ref: str, body: MemberStatusIn):
    m = member_for(patient_ref)
    if not m:
        raise HTTPException(404, "unknown member")
    status = body.status.upper()
    if status not in ("ACTIVE", "CLOSED"):
        raise HTTPException(422, "status must be ACTIVE or CLOSED")
    m.update(status=status, closedReason=body.reason if status == "CLOSED" else None)
    return member_public(m)


@app.get("/backoffice/reasons")
def reasons():
    return [{"code": k, "label": v} for k, v in REASONS.items()]


# ---------------------------------------------------------------------------
# Demo shortcuts
# ---------------------------------------------------------------------------
@app.post("/demo/claims/{claim_number}/decide")
async def decide(claim_number: str, body: DecideIn):
    """Demo shortcut: review and (if approved) pay this claim immediately."""
    c = CLAIMS.get(claim_number)
    if not c:
        raise HTTPException(404, "unknown claim")
    _review(c, body, "demo")
    if c["status"] == "APPROVED":
        await _pay_claim(c)
    else:
        await _notify(c)
    return {"claimNumber": c["claimNumber"], "claimId": c["claimId"], "decision": c["decision"],
            "refundAmount": c["refundAmount"], "walletReference": c["walletReference"], "status": c["status"],
            "reasonCode": c["reasonCode"]}


@app.post("/demo/patients/{patient_ref}/coverage")
def set_coverage(patient_ref: str, active: bool = True):
    m = member_for(patient_ref)
    if not m:
        raise HTTPException(404, "unknown member")
    m["status"] = "ACTIVE" if active else "CLOSED"
    return {"patientRef": patient_ref, "active": active}


@app.post("/demo/reset")
def reset():
    CLAIMS.clear()
    seed_members()
    PAYMENT_RUNS.clear()
    return {"ok": True}


@app.get("/health")
def health():
    return {"ok": True, "service": "cnss-mock (SIMULATED)", "claims": len(CLAIMS)}
