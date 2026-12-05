"""M4: stories A, B, C (and D) end to end against the running mocks (started by the `stack` fixture)."""
from decimal import Decimal

import pytest

from tests.conftest import wait_for

pytestmark = pytest.mark.integration
D = Decimal
SALMA, YOUSSEF = "212661234567", "212662345678"


def _patient(api, phone):
    pid = next(p["id"] for p in api.get("/patients").json() if p["phone"] == phone)
    return api.get(f"/patients/{pid}").json()


def _wallets(api):
    return {w["label"]: D(w["balance"]) for w in api.get("/demo/state").json()["wallets"]}


def _advance(api, aid):
    return api.get(f"/ops/advances/{aid}").json()


def _quote_and_confirm(api, phone=SALMA, total="800", drug="CARDIO_CHRONIC"):
    pharmacy_id = api.get("/pharmacies").json()[0]["id"]
    q = api.post("/sales/quote", json={"pharmacyId": pharmacy_id, "patientPhone": phone, "total": total,
                                       "drugClass": drug}).json()
    c = api.post(f"/sales/{q['saleId']}/confirm").json()
    return q, c


def test_story_a_happy_path(api):
    q, c = _quote_and_confirm(api)
    assert q["decision"] == "AUTO" and q["pAccept"] >= 0.90
    assert (D(q["expectedRefund"]), D(q["advance"]), D(q["patientShare"]), D(q["fee"])) == \
        (D("560.00"), D("504.00"), D("296.00"), D("1.86"))
    assert q["annualRate"] == "0.09" and q["expectedDays"] == 15 and q["totalToRepay"] == "505.86"
    assert c["status"] == "PAID" and c["advanceStatus"] == "CLAIM_SUBMITTED" and c["pharmacyReceived"] == "800.00"
    assert c["qr"]["base64Png"]
    assert _wallets(api)["Pharmacie Al Amal"] == D("800.00")

    r = api.post("/demo/cnss/decide", json={"decision": "ACCEPT"})
    assert r.status_code == 200, r.text
    adv = wait_for(lambda: (a := _advance(api, q["advanceId"]))["status"] == "REPAID" and a)
    assert adv["refundAmount"] == "560.00" and adv["repaidPrincipal"] == "504.00" and adv["repaidFee"] == "1.86"
    w = _wallets(api)
    assert w["CIH_COLLECTION"] == D("505.86")
    salma = _patient(api, SALMA)
    # 1000 top-up - 296 share + 560 refund - 505.86 repayment = 758.14 (54.14 of the refund stayed with Salma)
    assert D(salma["walletBalance"]) == D("758.14")
    assert salma["creditLine"]["used"] == "0.00"
    kpis = api.get("/ops/kpis").json()
    assert kpis["repaidTotal"] == "505.86" and kpis["feesEarnedByCih"] == "1.86" and kpis["outstanding"] == "0.00"


def test_story_b_rejected_claim_instalments(api):
    q, _ = _quote_and_confirm(api)
    api.post("/demo/cnss/decide", json={"decision": "REJECT"})
    adv = wait_for(lambda: (a := _advance(api, q["advanceId"]))["status"] == "IN_INSTALMENTS" and a)
    assert [i["amount"] for i in adv["instalments"]] == ["168.62", "168.62", "168.62"]
    assert adv["owed"] == "505.86"
    assert api.get("/ops/kpis").json()["inInstalments"] == 1

    r = api.post("/demo/clock/advance", json={"days": 95}).json()
    assert [i["status"] for i in r["instalmentsProcessed"]] == ["PAID", "PAID", "PAID"]
    adv = _advance(api, q["advanceId"])
    assert adv["status"] == "REPAID" and adv["owed"] == "0.00"
    assert _wallets(api)["CIH_COLLECTION"] == D("505.86")
    # 1000 - 296 - 3 x 168.62
    assert D(_patient(api, SALMA)["walletBalance"]) == D("198.14")


def test_story_c_anomaly_held_for_review(api):
    q, c = _quote_and_confirm(api, YOUSSEF, "1500", "BIOTHERAPY")
    assert q["anomaly"] is True and q["decision"] == "REVIEW" and q["status"] == "REVIEW"
    assert q["advance"] == "0.00" and q["patientShare"] == "1500.00" and q["fee"] == "0.00"
    assert any("ANOMALY" in r for r in q["reasons"])
    assert c["advanceStatus"] == "REVIEW" and c["claimNumber"] is None
    assert api.get("/ops/kpis").json()["reviewQueue"] == 1


def test_partial_refund_then_plan(api):
    q, _ = _quote_and_confirm(api)
    api.post("/demo/cnss/decide", json={"decision": "PARTIAL", "refundAmount": "400"})
    adv = wait_for(lambda: (a := _advance(api, q["advanceId"]))["status"] == "IN_INSTALMENTS" and a)
    assert adv["repaidPrincipal"] == "400.00" and adv["repaidFee"] == "0.00" and adv["owed"] == "105.86"
    assert [i["amount"] for i in adv["instalments"]] == ["35.29", "35.29", "35.28"]


def test_story_d_invoice_advance(api):
    r = api.post("/demo/story/D").json()
    assert r["status"] == "FUNDED"
    ph = api.get("/pharmacies").json()[0]["id"]
    ia = api.get(f"/pharmacies/{ph}/dashboard").json()["invoiceAdvances"][0]
    assert (ia["invoiceAmount"], ia["advancedAmount"], ia["fees"]) == ("12000.00", "9600.00", "144.00")


def test_cih_webhook_signature_and_dedup(api):
    ok = api.post("/demo/webhook/fire", json={"mode": "fresh"}).json()
    assert ok["status"] == 200 and ok["response"]["duplicate"] is False
    again = api.post("/demo/webhook/fire", json={"mode": "fresh"}).json()
    assert again["status"] == 200 and again["response"]["duplicate"] is True
    stale = api.post("/demo/webhook/fire", json={"mode": "documented"}).json()
    assert stale["status"] == 401  # fixed 2026-12-04 timestamp is outside the 300 s tolerance
    bad = api.post("/webhooks/cih", content=b'{"id":"evt_x"}', headers={"X-CIH-Signature": "t=1,v1=00"})
    assert bad.status_code == 401


def test_data_deletion(api):
    pid = next(p["id"] for p in api.get("/patients").json() if p["phone"] == SALMA)
    r = api.delete(f"/patients/{pid}/data")
    assert r.status_code == 200 and r.json()["status"] == "ACCEPTED"
    assert all(p["phone"] != SALMA for p in api.get("/patients").json())


def test_insurer_backoffice_review_then_payment_run(api, stack):
    """Realistic insurer flow: agent opens and approves the claim, nothing moves until the payment run."""
    import httpx

    q, c = _quote_and_confirm(api)
    n = c["claimNumber"]
    with httpx.Client(base_url=stack["cnss"], timeout=30) as ins:
        claim = ins.post(f"/backoffice/claims/{n}/open").json()
        assert claim["status"] == "IN_REVIEW" and claim["pharmacyRef"] == "PHA-000001"
        assert claim["suggestion"]["refundAmount"] == "560.00"
        assert "advance" not in str(claim).lower()  # the insurer never sees CIH's advance
        ins.post(f"/backoffice/claims/{n}/review", json={"decision": "ACCEPT"}).raise_for_status()
        assert _advance(api, q["advanceId"])["status"] == "CLAIM_SUBMITTED"  # approved, not yet paid
        run = ins.post("/backoffice/payment-runs").json()
        assert run["count"] == 1 and run["total"] == "560.00"
    adv = wait_for(lambda: (a := _advance(api, q["advanceId"]))["status"] == "REPAID" and a)
    assert D(adv["repaidPrincipal"]) + D(adv["repaidFee"]) == D("505.86")


def test_insurer_rejection_reason_reaches_ledger(api, stack):
    import httpx

    q, c = _quote_and_confirm(api)
    with httpx.Client(base_url=stack["cnss"], timeout=30) as ins:
        ins.post(f"/backoffice/claims/{c['claimNumber']}/review",
                 json={"decision": "REJECT", "reasonCode": "PIECES_MANQUANTES"}).raise_for_status()
    adv = wait_for(lambda: (a := _advance(api, q["advanceId"]))["status"] == "IN_INSTALMENTS" and a)
    assert adv["claimReason"] == "PIECES_MANQUANTES"


def _onboard(api, preset_label_start):
    preset = next(p for p in api.get("/demo/onboarding-presets").json() if p["label"].startswith(preset_label_start))
    body = {k: v for k, v in preset.items() if k != "label"}
    return body, api.post("/patients/onboard", json=body)


@pytest.mark.parametrize("who,expected", [("Amine", "IDENTITY_MISMATCH"), ("Nadia", "RIGHTS_CLOSED"),
                                          ("Omar", "NOT_MEMBER"), ("Leila", "NOT_PARTNER")])
def test_onboarding_refuses_non_eligible_patients(api, who, expected):
    body, r = _onboard(api, who)
    assert r.status_code == 200, r.text
    assert r.json()["eligibility"] == expected and r.json()["creditLine"] is None
    pharmacy_id = api.get("/pharmacies").json()[0]["id"]
    q = api.post("/sales/quote", json={"pharmacyId": pharmacy_id, "patientPhone": body["phone"], "total": "800",
                                       "drugClass": "CARDIO_CHRONIC"})
    assert q.status_code == 403 and "full price" in q.json()["detail"]


def test_onboarding_retry_after_rights_reopen(api, stack):
    import httpx

    body, r = _onboard(api, "Nadia")
    assert r.json()["eligibility"] == "RIGHTS_CLOSED"
    httpx.post(f"{stack['cnss']}/backoffice/members/{body['immatriculation']}/status", json={"status": "ACTIVE"})
    r = api.post("/patients/onboard", json=body)  # same phone: re-runs the check
    assert r.json()["eligibility"] == "VERIFIED" and r.json()["creditLine"]["status"] == "ACTIVE"
    assert api.post("/patients/onboard", json=body).status_code == 409


def test_one_membership_one_wallet(api):
    # Correct identity data for Salma's membership, but from a different phone/wallet
    body = {"phone": "212664000099", "firstName": "Salma", "lastName": "Bennani", "insurer": "CNSS",
            "immatriculation": "112233445", "cin": "AB123456", "birthDate": "1988-04-12"}
    r = api.post("/patients/onboard", json=body).json()
    assert r["eligibility"] == "ALREADY_LINKED" and r["creditLine"] is None


def test_seeded_patients_are_verified_and_claims_use_member_ref(api, stack):
    import httpx

    p = _patient(api, SALMA)
    assert p["eligibility"] == "VERIFIED" and p["insurerMemberRef"].endswith("3445")
    _, c = _quote_and_confirm(api)
    claim = httpx.get(f"{stack['cnss']}/backoffice/claims/{c['claimNumber']}").json()
    assert claim["patientRef"] == "112233445" and claim["member"]["status"] == "ACTIVE"
