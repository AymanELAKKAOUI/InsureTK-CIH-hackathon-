"""Client for our own mock insurer (mocks/cnss). SIMULATED: there is no public CNSS API."""
from __future__ import annotations

from decimal import Decimal

import httpx

from app.clients.base import ApiError, log_call
from app.config import settings


class CnssClient:
    service = "cnss"

    def __init__(self, http: httpx.Client | None = None, base_url: str | None = None):
        self.base = (base_url or settings.cnss_base_url).rstrip("/")
        self.http = http or httpx.Client(timeout=15)

    def _call(self, method: str, path: str, json: dict | None = None) -> dict:
        r = self.http.request(method, f"{self.base}{path}", json=json)
        body = r.json() if r.content else {}
        log_call(self.service, method, path, r.status_code, body.get("claimNumber") if isinstance(body, dict) else None)
        if r.status_code >= 400:
            raise ApiError(self.service, r.status_code, "CNSS_ERROR", str(body)[:200], body)
        return body

    def verify_member(self, immatriculation: str, cin: str, last_name: str, birth_date: str) -> dict:
        """Onboarding eligibility check. The insurer answers yes/no; it sends back no identity data."""
        return self._call("POST", "/members/verify", {"immatriculation": immatriculation, "cin": cin,
                                                       "lastName": last_name, "birthDate": birth_date})

    def coverage_check(self, patient_ref: str) -> dict:
        return self._call("POST", "/coverage/check", {"patientRef": patient_ref})

    def submit_claim(self, claim_id: str, patient_ref: str, drug_class: str, price: Decimal,
                     payout_contract_id: str, payout_phone: str, prescription_date: str | None = None,
                     docs_complete: bool = True, pharmacy_ref: str | None = None,
                     pharmacy_name: str | None = None) -> dict:
        # Only what an insurer needs: member, drug class, price, prescription. Nothing about the CIH advance.
        return self._call("POST", "/claims", {
            "claimId": claim_id, "patientRef": patient_ref,
            "items": [{"drugClass": drug_class, "price": f"{price:.2f}", "quantity": 1}],
            "prescriptionDate": prescription_date, "docsComplete": docs_complete,
            "pharmacyRef": pharmacy_ref, "pharmacyName": pharmacy_name,
            "payoutContractId": payout_contract_id, "payoutPhone": payout_phone,
        })

    def decide(self, claim_number: str, decision: str, refund_amount: Decimal | None,
               reason_code: str | None = None) -> dict:
        return self._call("POST", f"/demo/claims/{claim_number}/decide", {
            "decision": decision, "refundAmount": None if refund_amount is None else f"{refund_amount:.2f}",
            "reasonCode": reason_code})

    def set_coverage(self, patient_ref: str, active: bool) -> dict:
        r = self.http.post(f"{self.base}/demo/patients/{patient_ref}/coverage", params={"active": active})
        return r.json()

    def reset(self) -> None:
        self.http.post(f"{self.base}/demo/reset")
