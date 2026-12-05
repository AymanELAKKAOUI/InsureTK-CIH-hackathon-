"""Typed client for CIH BaaS Pro/TPE v1.0. SIMULATED by Prism serving docs/cih/baas-pro-tpe-openapi.yaml.

Conventions (BaaS doc 2.3): {"result": ...} / {"error": ...} envelopes, amounts as
{"value": "1250.00", "currency": "MAD"}, mandatory Idempotency-Key (UUID v4) on create calls,
error scenarios via the `Prefer: code=<http>, example=<scenario>` header.
"""
from __future__ import annotations

import copy
import logging
import time
import uuid
from decimal import Decimal

import httpx

from app import config
from app.clients.base import ApiError, TokenCache, log_call
from app.clients.baas_examples import EXAMPLES
from app.config import settings

log = logging.getLogger("insuretk.clients")
_tokens = TokenCache()

# Demo-panel scenario, applied to every BaaS call while set (e.g. "code=200, example=non_eligible").
_prefer: dict[str, str | None] = {"value": None}


def set_prefer(value: str | None) -> None:
    _prefer["value"] = value or None


def get_prefer() -> str | None:
    return _prefer["value"]


def money_obj(value: Decimal) -> dict:
    return {"value": f"{Decimal(value):.2f}", "currency": "MAD"}


class BaasClient:
    service = "baas"

    def __init__(self, http: httpx.Client | None = None, base_url: str | None = None):
        self.base = (base_url or settings.baas_base_url).rstrip("/")
        self.http = http or httpx.Client(timeout=15)
        self.last_mode = "prism"
        self._offline_until = 0.0  # after a failed connect, skip Prism for a while (Windows connect errors are slow)

    def _token(self) -> str:
        try:
            return _tokens.get(self.http, settings.baas_token_url, settings.baas_client_id,
                               settings.baas_client_secret, config.BAAS_SCOPES)
        except httpx.HTTPStatusError:
            # TODO(CIH-doc): if the OpenAPI file does not describe the token endpoint, Prism returns 404.
            # Prism accepts any non-empty bearer, so a sandbox placeholder keeps the flow working.
            return "sandbox"

    def _call(self, method: str, path: str, template: str | None = None, json: dict | None = None,
              params: dict | None = None, idempotent: bool = False) -> dict:
        headers: dict[str, str] = {}
        if idempotent:
            headers["Idempotency-Key"] = str(uuid.uuid4())
        prefer = get_prefer()
        if prefer:
            headers["Prefer"] = prefer
        if settings.baas_offline_fallback and time.time() < self._offline_until:
            return self._offline(method, template or path, prefer)
        try:
            headers["Authorization"] = f"Bearer {self._token()}"
            r = self.http.request(method, f"{self.base}{path}", json=json, params=params, headers=headers)
        except httpx.TransportError:
            if not settings.baas_offline_fallback:
                raise
            self._offline_until = time.time() + 30
            log.warning("Prism not reachable at %s: using documented example responses for 30 s", self.base)
            return self._offline(method, template or path, prefer)
        self.last_mode = "prism"
        body = r.json() if r.content else {}
        res = body.get("result", {}) if isinstance(body, dict) else {}
        ref = next((v for k, v in res.items() if k.endswith("Id") and isinstance(v, str)), None) \
            if isinstance(res, dict) else None
        log_call(self.service, method, path, r.status_code, ref)
        if r.status_code >= 400:
            err = body.get("error", {}) if isinstance(body, dict) else {}
            raise ApiError(self.service, r.status_code, err.get("code", "BAAS_ERROR"),
                           err.get("message", r.text[:200]), body)
        return body

    def _offline(self, method: str, template: str, prefer: str | None) -> dict:
        """Documented example response when Prism is down. Clearly logged as such."""
        self.last_mode = "offline-doc-example"
        status, body = EXAMPLES.get((method, template), (200, {"result": {}}))
        body = copy.deepcopy(body)
        if prefer:
            parts = dict(p.strip().split("=", 1) for p in prefer.split(",") if "=" in p)
            code, example = int(parts.get("code", "200")), parts.get("example", "")
            if code >= 400:
                log_call(self.service, method, template + " [offline]", code)
                raise ApiError(self.service, code, example.upper() or "SCENARIO",
                               f"Simulated scenario {example} (offline fallback)", None)
            if example == "non_eligible" and "eligible" in body.get("result", {}):
                body["result"].update(eligible=False, maxAmount=money_obj(Decimal(0)),
                                      reasons=["Non éligible (scénario simulé)"])
        log_call(self.service, method, template + " [offline doc example]", status)
        body["_sandbox"] = "offline-doc-example"
        return body

    # -- onboarding (4.1, 4.2) ---------------------------------------------
    def submit_kyb(self, legal_name: str, ice: str, tax_id: str, city: str, address: str) -> dict:
        return self._call("POST", "/onboarding/kyb", idempotent=True, json={
            "legalName": legal_name, "legalForm": "ENTREPRISE_INDIVIDUELLE", "ice": ice, "taxId": tax_id,
            "creationDate": "2019-01-15", "activity": {"code": "COMMERCE_DETAIL", "label": "Officine de pharmacie"},
            "address": {"line1": address, "city": city},
        })["result"]

    def submit_kyc(self, onboarding_id: str, first: str, last: str, phone: str) -> dict:
        return self._call("POST", "/onboarding/kyc", idempotent=True, json={
            "onboardingId": onboarding_id,
            "persons": [{"role": "DIRIGEANT", "firstName": first, "lastName": last, "birthDate": "1980-01-01",
                         "nationality": "MA", "idDocument": {"type": "CIN", "number": "SANDBOX01",
                                                             "expiryDate": "2031-01-01"},
                         "ownershipPercent": 100, "phoneNumber": phone, "email": "pharmacie@example.ma"}],
        })["result"]

    def verify_identity(self, person_id: str) -> dict:
        return self._call("POST", "/identity/proof", idempotent=True, json={
            "personId": person_id, "selfieImage": "sandbox", "documentFrontImage": "sandbox",
            "livenessSessionId": "lvs_sandbox"})["result"]

    def sign_agreement(self, onboarding_id: str, signer_id: str) -> dict:
        return self._call("POST", "/onboarding/esign", idempotent=True, json={
            "onboardingId": onboarding_id, "signerId": signer_id,
            "documents": ["CGU", "CONVENTION_COMPTE", "CONDITIONS_TARIFAIRES"], "otp": config.SANDBOX_OTP})["result"]

    def create_account(self, onboarding_id: str, label: str) -> dict:
        return self._call("POST", "/accounts", idempotent=True, json={
            "onboardingId": onboarding_id, "accountType": "COMPTE_COURANT_PRO", "currency": "MAD", "label": label,
            "merchantEnabled": True})["result"]

    # -- notifications (4.5) --------------------------------------------------
    def create_webhook_subscription(self, url: str, events: list[str]) -> dict:
        return self._call("POST", "/webhooks/subscriptions", json={
            "url": url, "events": events, "description": "InsureTK pharmacy notifications"})["result"]

    # -- consent and personal data (5.3) ---------------------------------------
    def create_consent(self, subject_id: str, proof: str) -> dict:
        # TODO(CIH-doc 5.3.1): subjectId is documented as a personId/onboardingId. Patients have no BaaS
        # personId, so we send our own pseudonymous patient reference. Confirm with CIH.
        return self._call("POST", "/consent", json={
            "subjectId": subject_id, "purposes": ["SCORING_FINANCEMENT", "PARTAGE_DONNEES_COMPTE"],
            "durationDays": 365, "channel": "APP_PARTENAIRE", "proof": proof})["result"]

    def delete_subject_data(self, subject_id: str) -> dict:
        return self._call("DELETE", f"/subject/{subject_id}/data", template="/subject/{subjectId}/data")["result"]

    # -- collect (5.1) ---------------------------------------------------------
    def create_payment_link(self, account_id: str, amount: Decimal, description: str, reference: str) -> dict:
        return self._call("POST", "/payment-links", idempotent=True, json={
            "accountId": account_id, "amount": money_obj(amount), "description": description,
            "reference": reference, "allowedMethods": ["CARD", "INSTANT_TRANSFER"]})["result"]

    def create_qr_code(self, account_id: str, amount: Decimal, reference: str) -> dict:
        return self._call("POST", "/qr-codes", idempotent=True, json={
            "accountId": account_id, "type": "DYNAMIC", "amount": money_obj(amount), "reference": reference})["result"]

    # -- insights (6.1) ------------------------------------------------------
    def cash_flow_forecast(self, account_id: str, horizon_days: int = 30) -> dict:
        return self._call("GET", "/insights/cash-flow-forecast",
                          params={"accountId": account_id, "horizonDays": horizon_days, "granularity": "WEEK"})["result"]

    def working_capital(self, account_id: str) -> dict:
        return self._call("GET", "/insights/working-capital",
                          params={"accountId": account_id, "period": "LAST_6_MONTHS"})["result"]

    # -- financing and e-invoicing (6.2, 6.3) ------------------------------------
    def create_invoice(self, seller_account_id: str, buyer_name: str, buyer_ice: str, net: Decimal,
                       vat_percent: int, issue_date: str, due_date: str, description: str) -> dict:
        return self._call("POST", "/einvoicing/invoices", idempotent=True, json={
            "sellerAccountId": seller_account_id, "buyer": {"legalName": buyer_name, "ice": buyer_ice},
            "issueDate": issue_date, "dueDate": due_date, "currency": "MAD",
            "lines": [{"description": description, "quantity": 1, "unitPrice": f"{net:.2f}",
                       "vatRatePercent": vat_percent}]})["result"]

    def check_financing_eligibility(self, account_id: str, amount: Decimal, consent_id: str,
                                    product: str = "AVANCE_FACTURE") -> dict:
        return self._call("POST", "/financing/eligibility", json={
            "accountId": account_id, "product": product, "requestedAmount": money_obj(amount),
            "consentId": consent_id})["result"]

    def request_invoice_advance(self, eligibility_id: str, account_id: str, invoice_id: str,
                                rate_percent: int = config.INVOICE_ADVANCE_RATE_PERCENT) -> dict:
        return self._call("POST", "/financing/invoice-advance", idempotent=True, json={
            "eligibilityId": eligibility_id, "accountId": account_id, "invoiceId": invoice_id,
            "advanceRatePercent": rate_percent})["result"]
