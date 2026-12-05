"""Webhook receivers (functional, our own code).

CIH: X-CIH-Signature: t=<unix>,v1=<hex>, HMAC-SHA256 of "<t>.<raw body>" with the subscription's
signingSecret (BaaS doc 7.3). Reject if |now - t| > tolerance, deduplicate on event id, answer 2xx
fast and process in the background.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from decimal import Decimal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel
from sqlmodel import Session, select

from app import db
from app.config import settings
from app.db import engine
from app.models import InvoiceAdvance, WebhookEvent, WebhookSubscription
from app.services import repayments

log = logging.getLogger("insuretk.webhooks")
router = APIRouter(tags=["webhooks"])


def sign(secret: str, t: int, raw_body: bytes) -> str:
    return hmac.new(secret.encode(), f"{t}.".encode() + raw_body, hashlib.sha256).hexdigest()


def parse_signature_header(header: str) -> tuple[int | None, str]:
    parts = dict(p.strip().split("=", 1) for p in (header or "").split(",") if "=" in p)
    try:
        t = int(parts.get("t", ""))
    except ValueError:
        t = None
    return t, parts.get("v1", "")


def verify_signature(raw_body: bytes, header: str, secrets: list[str], tolerance: int | None = None,
                     now: float | None = None) -> bool:
    tolerance = settings.webhook_tolerance_seconds if tolerance is None else tolerance
    t, received = parse_signature_header(header)
    if not t or not received:
        return False
    if tolerance > 0 and abs((now or time.time()) - t) > tolerance:
        return False
    return any(hmac.compare_digest(sign(s, t, raw_body), received) for s in secrets if s)


def _secrets(session: Session) -> list[str]:
    subs = session.exec(select(WebhookSubscription)).all()
    return list({s.signing_secret for s in subs} | {settings.cih_webhook_secret})


def _process_cih_event(event_id: str) -> None:
    with Session(engine) as session:
        ev = session.get(WebhookEvent, event_id)
        if not ev or ev.processed:
            return
        data = ev.payload.get("data", {})
        if ev.type == "financing.status_changed":
            ia = session.exec(select(InvoiceAdvance).where(
                InvoiceAdvance.financing_id == data.get("financingId"))).first()
            if ia:
                ia.status = data.get("status", ia.status)
                session.add(ia)
        db.audit(session, "CIH", f"WEBHOOK_{ev.type.upper().replace('.', '_')}", f"event:{ev.id}",
                 data={k: v for k, v in data.items() if k != "customer"})
        ev.processed = True
        session.add(ev)
        session.commit()


@router.post("/webhooks/cih")
async def cih_webhook(request: Request, background: BackgroundTasks):
    raw = await request.body()
    header = request.headers.get("X-CIH-Signature", "")
    with Session(engine) as session:
        if not verify_signature(raw, header, _secrets(session)):
            db.audit(session, "CIH", "WEBHOOK_REJECTED", "", reason="bad signature or stale timestamp")
            session.commit()
            raise HTTPException(401, "Invalid signature or timestamp outside tolerance")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            raise HTTPException(400, "Body is not JSON")
        event_id = payload.get("id")
        if not event_id:
            raise HTTPException(400, "Missing event id")
        if session.get(WebhookEvent, event_id):
            return {"received": True, "duplicate": True}
        session.add(WebhookEvent(id=event_id, type=payload.get("type", ""), payload=payload))
        db.audit(session, "CIH", "WEBHOOK_RECEIVED", f"event:{event_id}", type=payload.get("type"))
        session.commit()
    background.add_task(_process_cih_event, event_id)
    return {"received": True, "duplicate": False}


class CnssCallback(BaseModel):
    claimNumber: str
    claimId: str | None = None
    decision: str
    refundAmount: str = "0"
    walletReference: str | None = None
    reasonCode: str | None = None


def _process_cnss(cb: CnssCallback) -> None:
    with Session(engine) as session:
        res = repayments.handle_claim_decision(session, cb.claimNumber, cb.decision, Decimal(cb.refundAmount),
                                               cb.walletReference, cb.reasonCode)
        log.info("cnss decision processed: %s", res)


@router.post("/webhooks/cnss")
def cnss_webhook(cb: CnssCallback, background: BackgroundTasks):
    """Callback from our mock insurer (SIMULATED). No signature: in production this would be mTLS/VPN."""
    dedup_id = f"cnss:{cb.claimNumber}:{cb.decision}"
    with Session(engine) as session:
        if session.get(WebhookEvent, dedup_id):
            return {"received": True, "duplicate": True}
        session.add(WebhookEvent(id=dedup_id, source="CNSS", type="claim.decided", payload=cb.model_dump()))
        session.commit()
    background.add_task(_process_cnss, cb)
    return {"received": True, "duplicate": False}
