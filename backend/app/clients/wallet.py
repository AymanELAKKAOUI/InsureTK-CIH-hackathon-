"""Typed client for the CIH Wallet API (Wallet Management Kit v2.0.20). SIMULATED by mocks/wallet.

Money operations follow simulation -> OTP -> confirmation. Amounts are plain strings.
Documented field-name typos are sent as documented: "Amout" (wallet-to-merchant and
wallet-to-wallet simulation), "clentNote" (wallet-to-wallet).
"""
from __future__ import annotations

from decimal import Decimal

import httpx

from app import config
from app.clients.base import ApiError, TokenCache, log_call
from app.config import settings

_tokens = TokenCache()


def parse_amount(value) -> Decimal:
    """Balances can come back with a comma decimal ("12556,88"); accept both."""
    s = str(value).strip().replace(" ", "")
    if "," in s and "." in s:  # "12.556,88" style
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    return Decimal(s)


def amt(value: Decimal) -> str:
    return f"{Decimal(value):.2f}"


class WalletClient:
    service = "wallet"

    def __init__(self, http: httpx.Client | None = None, base_url: str | None = None):
        self.base = (base_url or settings.wallet_base_url).rstrip("/")
        self.http = http or httpx.Client(timeout=15)

    # -- plumbing ---------------------------------------------------------
    def _headers(self) -> dict:
        tok = _tokens.get(self.http, settings.wallet_token_url, settings.wallet_client_id,
                          settings.wallet_client_secret, "WalletScope")
        return {"Authorization": f"Bearer {tok}"}

    def _call(self, method: str, path: str, json: dict | None = None, params: dict | None = None):
        r = self.http.request(method, f"{self.base}{path}", json=json, params=params, headers=self._headers())
        body = r.json() if r.content else {}
        ref = None
        if isinstance(body, dict):
            res = body.get("result") if isinstance(body.get("result"), dict) else body
            ref = res.get("referenceId") or res.get("transactionReference") or res.get("token") or res.get("contractId")
        log_call(self.service, method, path, r.status_code, ref)
        if r.status_code >= 400:
            err = body.get("error", {}) if isinstance(body, dict) else {}
            raise ApiError(self.service, r.status_code, err.get("code", "WALLET_ERROR"),
                           err.get("message", r.text[:200]), body)
        return body

    # -- client wallet ------------------------------------------------------
    def precreate(self, phone: str, first_name: str, last_name: str, operator: str = "IAM") -> str:
        body = self._call("POST", "/1.0/wallet", params={"state": "precreate"}, json={
            "phoneNumber": phone, "phoneOperator": operator, "clientFirstName": first_name,
            "clientLastName": last_name, "email": "", "placeOfBirth": "", "dateOfBirth": "",
            "clientAddress": "", "gender": "", "legalType": "", "legalId": "",
        })
        return body["result"]["token"]

    def activate(self, token: str, otp: str = config.SANDBOX_OTP) -> dict:
        return self._call("POST", "/1.0/wallet", params={"state": "activate"},
                          json={"otp": otp, "token": token})["result"]

    def balance(self, contract_id: str) -> Decimal:
        body = self._call("GET", "/1.0/wallet/balance", params={"contractid": contract_id})
        return parse_amount(body["result"]["balance"][0]["value"])

    def history(self, contract_id: str, page: int = 1) -> list[dict]:
        return self._call("GET", "/1.0/wallet/operations",
                          params={"contractid": contract_id, "PageNumber": page})["result"]

    # -- merchant wallet ----------------------------------------------------
    def merchant_create(self, company_name: str, mobile: str, last_name: str, city: str,
                        category: str = "PHARMACY") -> str:
        body = self._call("POST", "/2.0/merchants", json={
            "LastName": last_name, "MobileNumber": mobile, "Provider": "IAM", "Email": "",
            "ActivitySector": "Health", "ActivityType": "Pharmacy", "City": city, "Country": "MAROC",
            "CompanyName": company_name, "MerchantCategory": category, "LegalStructure": "ENTREPRISE_INDIVIDUELLE",
        })
        return body["result"]["token"]

    def merchant_activate(self, token: str, otp: str = config.SANDBOX_OTP) -> str:
        return self._call("POST", "/2.0/merchant/activate", json={"Token": token, "Otp": otp})["result"]["contractId"]

    def qr_dynamic(self, phone: str, contract_id: str, amount: Decimal) -> dict:
        return self._call("POST", "/1.0/wallet/pro/qrcode/dynamic",
                          json={"phoneNumber": phone, "contractId": contract_id, "amount": amt(amount)})["result"]

    def pay_merchant(self, client_contract_id: str, client_phone: str, merchant_phone: str, amount: Decimal,
                     note: str, qr_code: str | None = None, otp: str = config.SANDBOX_OTP) -> str:
        """WalletToMerchant: simulation -> OTP -> confirmation. Returns the wallet referenceId."""
        sim = self._call("POST", "/1.0/wallet/Transfer/WalletToMerchant", params={"step": "simulation"}, json={
            "clientNote": note, "clientContractId": client_contract_id, "Amout": amt(amount),
            "clientPhoneNumber": client_phone, "merchantPhoneNumber": merchant_phone,
        })["result"]
        ref = sim["referenceId"]
        self._call("POST", "/1.0/wallet/walletToMerchant/cash/out/otp", json={"phoneNumber": client_phone})
        self._call("POST", "/1.0/wallet/Transfer/WalletToMerchant", params={"step": "confirmation"}, json={
            "ClientPhoneNumber": client_phone, "ClientContractId": client_contract_id, "OTP": otp,
            "ReferenceId": ref, "DestinationPhone": merchant_phone, "QrCode": qr_code,
            "MCC": config.MCC_PHARMACY, "AmountInputMode": "ENTERED" if qr_code is None else "QR", "fees": "0",
        })
        return ref

    def merchant_cash_in(self, contract_id: str, amount: Decimal) -> str:
        """MerchantCashIn: how CIH disburses the advance to the pharmacy. Returns transactionReference."""
        sim = self._call("POST", "/2.0/merchant/cash/in/simulation",
                         json={"Amount": amt(amount), "ContractId": contract_id})["result"]
        conf = self._call("POST", "/2.0/merchant/cash/in/confirmation",
                          json={"Token": sim["token"], "Amount": amt(amount)})["result"]
        return conf["transactionReference"]

    def cash_in_v2(self, contract_id: str, phone: str, amount: Decimal, note: str, level: str = "1") -> str:
        """Cash IN V2 (responses are not wrapped in "result" in the doc, section 3.29)."""
        sim = self._call("POST", "/2.0/transfer/cash/in/simulation", json={
            "contractId": contract_id, "level": level, "phoneNumber": phone, "amount": amt(amount),
            "clientNote": note, "fees": "0.00"})
        sim = sim.get("result", sim)
        conf = self._call("POST", "/2.0/transfer/cash/in/confirmation",
                          json={"amount": amt(amount), "token": sim["token"], "fees": "0.00"})
        return conf.get("result", conf)["transactionReference"]

    def wallet_to_wallet(self, src_contract_id: str, src_phone: str, dest_phone: str, amount: Decimal,
                         note: str, otp: str = config.SANDBOX_OTP) -> str:
        sim = self._call("POST", "/1.0/wallet/transfer/wallet", params={"step": "simulation"}, json={
            "clentNote": note, "contractId": src_contract_id, "amout": amt(amount), "fees": "0",
            "destinationPhone": dest_phone, "mobileNumber": src_phone,
        })["result"]
        self._call("POST", "/1.0/wallet/transfer/wallet/otp", json={"phoneNumber": src_phone})
        self._call("POST", "/1.0/wallet/transfer/wallet", params={"step": "confirmation"}, json={
            "mobileNumber": src_phone, "contractId": src_contract_id, "otp": otp,
            "referenceId": sim["referenceId"], "destinationPhone": dest_phone, "fees": "0",
        })
        return sim["referenceId"]

    def transaction_status(self, reference_id: str) -> dict:
        return self._call("POST", "/2.0/transaction/status", json={"referenceId": reference_id})

    def reconciliation(self, date: str) -> dict:
        return self._call("POST", "/2.0/transaction/reconciliation/j1", json={"date": date})["result"]

    # -- mock-only helpers --------------------------------------------------
    def mock_reset(self) -> None:
        self.http.post(f"{self.base}/mock/reset")
        _tokens.clear()

    def mock_wallets(self) -> list[dict]:
        return self.http.get(f"{self.base}/mock/wallets").json()
