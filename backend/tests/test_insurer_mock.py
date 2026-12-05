"""Mock insurer back-office: adjudication checks, tariff and agent decisions (no network needed)."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import config
from mocks.cnss import app as cnss


@pytest.fixture()
def http(monkeypatch):
    async def _no_notify(claim):  # don't call InsureTK from unit tests
        claim["notifiedAt"] = "test"
    monkeypatch.setattr(cnss, "_notify", _no_notify)
    client = TestClient(cnss.app)
    client.post("/demo/reset")
    return client


SALMA, YOUSSEF, KARIM, NADIA = "112233445", "223344556", "334455667", "445566778"


def _claim(http, ref=SALMA, price="800.00", drug="CARDIO_CHRONIC", docs=True, days=2):
    body = {"claimId": "ITK-1", "patientRef": ref, "items": [{"drugClass": drug, "price": price}],
            "docsComplete": docs, "prescriptionDate": (date.today() - timedelta(days=days)).isoformat(),
            "pharmacyRef": "PHA-000001", "pharmacyName": "Pharmacie Al Amal"}
    return http.post("/claims", json=body).json()["claimNumber"]


def test_tariff_rates_match_backend_config():
    assert {k: str(v) for k, v in cnss.TARIFF_RATES.items()} == \
        {k: f"{float(v['refund_rate']):.2f}" for k, v in config.DRUG_CLASSES.items()}


def test_clean_claim_suggests_tariff_and_hides_payout(http):
    n = _claim(http)
    c = http.get(f"/backoffice/claims/{n}").json()
    assert all(k["ok"] for k in c["checks"])
    assert c["suggestion"] == {"decision": "ACCEPT", "refundAmount": "560.00", "reasonCode": None}
    assert "payoutContractId" not in c and "payoutPhone" not in c


def test_closed_rights_and_missing_documents_and_old_prescription(http):
    http.post(f"/backoffice/members/{KARIM}/status", json={"status": "CLOSED", "reason": "test"})
    assert http.post("/coverage/check", json={"patientRef": KARIM}).json()["active"] is False
    c = http.get(f"/backoffice/claims/{_claim(http, ref=KARIM)}").json()
    assert c["suggestion"]["decision"] == "REJECT" and c["suggestion"]["reasonCode"] == "DROITS_FERMES"
    c = http.get(f"/backoffice/claims/{_claim(http, ref='999000111')}").json()
    assert c["suggestion"]["reasonCode"] == "NON_AFFILIE"
    c = http.get(f"/backoffice/claims/{_claim(http, ref=YOUSSEF, docs=False)}").json()
    assert c["suggestion"]["reasonCode"] == "PIECES_MANQUANTES"
    c = http.get(f"/backoffice/claims/{_claim(http, ref=SALMA, days=120)}").json()
    assert c["suggestion"]["reasonCode"] == "HORS_DELAI"


def test_review_flow_accept_at_lower_amount_becomes_partial(http):
    n = _claim(http)
    assert http.post(f"/backoffice/claims/{n}/open").json()["status"] == "IN_REVIEW"
    c = http.post(f"/backoffice/claims/{n}/review", json={"decision": "ACCEPT", "refundAmount": "400"}).json()
    assert (c["status"], c["decision"], c["refundAmount"], c["reasonCode"]) == ("APPROVED", "PARTIAL", "400.00", "BASE_PLAFONNEE")
    assert http.post(f"/backoffice/claims/{n}/review", json={"decision": "REJECT"}).status_code == 409


def test_reject_uses_suggested_reason_and_counts_in_stats(http):
    n = _claim(http, docs=False)
    c = http.post(f"/backoffice/claims/{n}/review", json={"decision": "REJECT"}).json()
    assert (c["status"], c["reasonCode"]) == ("REJECTED", "PIECES_MANQUANTES")
    s = http.get("/backoffice/stats").json()
    assert s["rejected"] == 1 and s["rejectionRate"] == 1.0 and s["toReview"] == 0


def test_duplicate_detected_after_approval(http):
    first = _claim(http)
    http.post(f"/backoffice/claims/{first}/review", json={"decision": "ACCEPT"})
    c = http.get(f"/backoffice/claims/{_claim(http)}").json()
    assert c["suggestion"]["reasonCode"] == "DOUBLON"


@pytest.mark.parametrize("body,expected", [
    ({"immatriculation": SALMA, "cin": "ab123456", "lastName": "BENNANI", "birthDate": "1988-04-12"},
     {"found": True, "identityMatch": True, "active": True, "memberRef": SALMA}),
    ({"immatriculation": SALMA, "cin": "ZZ999999", "lastName": "Bennani", "birthDate": "1988-04-12"},
     {"found": True, "identityMatch": False, "active": False, "memberRef": None}),
    ({"immatriculation": NADIA, "cin": "FG456789", "lastName": "Tazi", "birthDate": "1992-06-02"},
     {"found": True, "identityMatch": True, "active": False, "memberRef": NADIA}),
    ({"immatriculation": "999000111", "cin": "HH111222", "lastName": "Idrissi", "birthDate": "1985-03-03"},
     {"found": False, "identityMatch": False, "active": False, "memberRef": None}),
])
def test_member_verification(http, body, expected):
    r = http.post("/members/verify", json=body).json()
    assert {k: r[k] for k in expected} == expected
    assert "cin" not in r and "birthDate" not in r and "firstName" not in r  # yes/no only, no identity data back


def test_member_list_never_exposes_cin_or_birth_date(http):
    for m in http.get("/backoffice/members").json():
        assert "cin" not in m and "birthDate" not in m
