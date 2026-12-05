"""SIMULATED insurer (our own mock CNSS / AMO) on :4030.

There is no public CNSS API. This mock stands in for the insurer so the demo can run end to end.
Refund amounts it pays are synthetic demo values, not real AMO tariffs.

Run: .venv\\Scripts\\python -m uvicorn mocks.cnss.app:app --port 4030
"""
from __future__ import annotations

import logging
import os
import random
from datetime import datetime, timezone
from decimal import Decimal

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

log = logging.getLogger("cnss-mock")
logging.basicConfig(level=logging.INFO, format="%(asctime)s cnss-mock %(message)s")

WALLET_BASE_URL = os.getenv("WALLET_BASE_URL", "http://127.0.0.1:4020")
WALLET_TOKEN_URL = os.getenv("WALLET_TOKEN_URL", f"{WALLET_BASE_URL}/invoke/pub.apigateway.oauth2/getAccessToken")
CALLBACK_URL = os.getenv("CNSS_CALLBACK_URL", "http://127.0.0.1:8000/webhooks/cnss")

app = FastAPI(title="Mock CNSS insurer - SIMULATED", version="0.1")

CLAIMS: dict[str, dict] = {}
INACTIVE_PATIENTS: set[str] = set()


class CoverageIn(BaseModel):
    patientRef: str


class Item(BaseModel):
    drugClass: str
    price: str


class ClaimIn(BaseModel):
    claimId: str
    patientRef: str
    items: list[Item]
    # Our mock's own fields: where the insurer pays the refund (the patient's registered CIH wallet).
    payoutContractId: str | None = None
    payoutPhone: str | None = None


class DecideIn(BaseModel):
    decision: str  # ACCEPT | PARTIAL | REJECT
    refundAmount: str | None = None


@app.post("/coverage/check")
def coverage_check(body: CoverageIn):
    return {"active": body.patientRef not in INACTIVE_PATIENTS, "regime": "AMO"}


@app.post("/claims")
def submit_claim(body: ClaimIn):
    number = f"CNSS-{datetime.now():%Y%m%d}-{random.randint(100000, 999999)}"
    CLAIMS[number] = {**body.model_dump(), "claimNumber": number, "status": "RECEIVED",
                      "receivedAt": datetime.now(timezone.utc).isoformat()}
    log.info("claim %s received for %s (%d items)", number, body.claimId, len(body.items))
    return {"claimNumber": number, "status": "RECEIVED"}


@app.get("/claims/{claim_number}")
def get_claim(claim_number: str):
    c = CLAIMS.get(claim_number)
    if not c:
        raise HTTPException(404, "unknown claim")
    return c


async def _wallet_token(client: httpx.AsyncClient) -> str:
    r = await client.post(WALLET_TOKEN_URL, data={"grant_type": "client_credentials", "client_id": "cnss-mock",
                                                  "client_secret": "cnss-mock", "scope": "WalletScope"})
    r.raise_for_status()
    return r.json()["access_token"]


async def _pay_refund(claim: dict, amount: Decimal) -> str:
    """Credit the patient's wallet with Cash IN V2 (simulation then confirmation)."""
    async with httpx.AsyncClient(timeout=10) as client:
        h = {"Authorization": f"Bearer {await _wallet_token(client)}"}
        sim = await client.post(f"{WALLET_BASE_URL}/2.0/transfer/cash/in/simulation", headers=h, json={
            "contractId": claim.get("payoutContractId"), "level": "1", "phoneNumber": claim.get("payoutPhone"),
            "amount": f"{amount:.2f}", "clientNote": f"AMO refund {claim['claimNumber']}", "fees": "0.00"})
        sim.raise_for_status()
        tok = sim.json()["token"]
        conf = await client.post(f"{WALLET_BASE_URL}/2.0/transfer/cash/in/confirmation", headers=h,
                                 json={"amount": f"{amount:.2f}", "token": tok, "fees": "0.00"})
        conf.raise_for_status()
        return conf.json()["transactionReference"]


@app.post("/demo/claims/{claim_number}/decide")
async def decide(claim_number: str, body: DecideIn):
    claim = CLAIMS.get(claim_number)
    if not claim:
        raise HTTPException(404, "unknown claim")
    decision = body.decision.upper()
    if decision not in ("ACCEPT", "PARTIAL", "REJECT"):
        raise HTTPException(422, "decision must be ACCEPT, PARTIAL or REJECT")
    amount = Decimal(body.refundAmount or "0") if decision != "REJECT" else Decimal("0")
    wallet_ref = None
    if amount > 0:
        wallet_ref = await _pay_refund(claim, amount)
    claim.update(status={"ACCEPT": "ACCEPTED", "PARTIAL": "PARTIALLY_ACCEPTED", "REJECT": "REJECTED"}[decision],
                 refundAmount=f"{amount:.2f}", walletReference=wallet_ref,
                 decidedAt=datetime.now(timezone.utc).isoformat())
    payload = {"claimNumber": claim_number, "claimId": claim["claimId"], "decision": decision,
               "refundAmount": f"{amount:.2f}", "walletReference": wallet_ref}
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            cb = await client.post(CALLBACK_URL, json=payload)
            log.info("callback %s -> %s", CALLBACK_URL, cb.status_code)
        except httpx.HTTPError as e:  # backend down: the claim is still decided
            log.warning("callback failed: %s", e)
    return {**payload, "status": claim["status"]}


@app.post("/demo/patients/{patient_ref}/coverage")
def set_coverage(patient_ref: str, active: bool = True):
    (INACTIVE_PATIENTS.discard if active else INACTIVE_PATIENTS.add)(patient_ref)
    return {"patientRef": patient_ref, "active": active}


@app.post("/demo/reset")
def reset():
    CLAIMS.clear()
    INACTIVE_PATIENTS.clear()
    return {"ok": True}


@app.get("/health")
def health():
    return {"ok": True, "service": "cnss-mock (SIMULATED)", "claims": len(CLAIMS)}
