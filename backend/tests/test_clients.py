"""M1: client smoke tests, in-process against the mock apps (no ports needed)."""
from decimal import Decimal

from fastapi.testclient import TestClient

from app.clients import base
from app.clients.baas import BaasClient
from app.clients.wallet import WalletClient, parse_amount
from app.config import settings
from mocks.cnss.app import app as cnss_app
from mocks.wallet.app import app as wallet_app


def wallet_client() -> WalletClient:
    http = TestClient(wallet_app)
    http.post("/mock/reset")
    return WalletClient(http=http, base_url="http://testserver")


def test_parse_amount_comma_and_dot():
    assert parse_amount("12556,88") == Decimal("12556.88")
    assert parse_amount("12556.88") == Decimal("12556.88")
    assert parse_amount("12.556,88") == Decimal("12556.88")


def test_redaction():
    assert base.redact("phone 212661234567 ok") == "phone 2126XXXX4567 ok"


def test_token_cached_per_scope(monkeypatch):
    monkeypatch.setattr(settings, "wallet_token_url", "http://testserver/invoke/pub.apigateway.oauth2/getAccessToken")
    http = TestClient(wallet_app)
    cache = base.TokenCache()
    t1 = cache.get(http, settings.wallet_token_url, "a", "b", "WalletScope")
    t2 = cache.get(http, settings.wallet_token_url, "a", "b", "WalletScope")
    t3 = cache.get(http, settings.wallet_token_url, "a", "b", "OtherScope")
    assert t1 == t2 and t1 != t3


def test_wallet_flow_smoke(monkeypatch):
    monkeypatch.setattr(settings, "wallet_token_url", "http://testserver/invoke/pub.apigateway.oauth2/getAccessToken")
    w = wallet_client()
    contract = w.activate(w.precreate("212661234567", "Salma", "Bennani"))["contractId"]
    assert contract.startswith("LAN")
    w.cash_in_v2(contract, "212661234567", Decimal("100"), "topup")
    assert w.balance(contract) == Decimal("100.00")
    m = w.merchant_activate(w.merchant_create("Pharmacie Test", "212661000111", "Owner", "Ifrane"))
    w.pay_merchant(contract, "212661234567", "212661000111", Decimal("30"), "test")
    w.merchant_cash_in(m, Decimal("50"))
    assert w.balance(contract) == Decimal("70.00") and w.balance(m) == Decimal("80.00")
    assert w.qr_dynamic("212661000111", m, Decimal("30"))["base64Content"]


def test_wallet_mock_accepts_typo_and_correct_spelling(monkeypatch):
    monkeypatch.setattr(settings, "wallet_token_url", "http://testserver/invoke/pub.apigateway.oauth2/getAccessToken")
    w = wallet_client()
    c = w.activate(w.precreate("212661234567", "S", "B"))["contractId"]
    h = w._headers()
    for key in ("Amout", "Amount"):
        r = w.http.post("http://testserver/1.0/wallet/Transfer/WalletToMerchant?step=simulation", headers=h, json={
            "clientNote": "x", "clientContractId": c, key: "5", "clientPhoneNumber": "212661234567",
            "merchantPhoneNumber": "212600000001"})
        assert r.status_code == 200 and r.json()["result"]["amount"] == "5"


def test_cnss_mock_smoke():
    http = TestClient(cnss_app)
    http.post("/demo/reset")
    assert http.post("/coverage/check", json={"patientRef": "112233445"}).json() == {"active": True, "regime": "AMO", "found": True}
    assert http.post("/coverage/check", json={"patientRef": "pat_1"}).json()["found"] is False
    r = http.post("/claims", json={"claimId": "c1", "patientRef": "112233445", "items": [{"drugClass": "X", "price": "1"}]})
    assert r.json()["status"] == "RECEIVED"
    c = http.get(f"/claims/{r.json()['claimNumber']}").json()
    assert c["status"] == "RECEIVED" and c["suggestion"]["reasonCode"] == "NON_REMBOURSABLE"


def test_baas_offline_fallback(monkeypatch):
    monkeypatch.setattr(settings, "baas_token_url", "http://127.0.0.1:9/token")
    monkeypatch.setattr(settings, "baas_offline_fallback", True)
    b = BaasClient(base_url="http://127.0.0.1:9")
    assert b.create_consent("pat_000001", "proof")["consentId"] == "cns_5H7J"
    assert b.last_mode == "offline-doc-example"
