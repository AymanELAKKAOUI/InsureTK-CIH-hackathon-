"""SIMULATED CIH Wallet API (Wallet Management Kit v2.0.20) on :4020.

Mirrors the paths and JSON shapes of 01_CIH_Wallet_API_Documentation_v2.0.20.pdf.
Keeps balances in memory per contractId and moves money on each confirmation.
Sandbox OTP is always 123456. Not a CIH product: a demo stand-in.

Run: .venv\\Scripts\\python -m uvicorn mocks.wallet.app:app --port 4020
"""
from __future__ import annotations

import base64
import io
import logging
import random
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

log = logging.getLogger("wallet-mock")
logging.basicConfig(level=logging.INFO, format="%(asctime)s wallet-mock %(message)s")

OTP = "123456"
CIH_COLLECTION_PHONE = "212600000001"
CIH_DISBURSEMENT_PHONE = "212600000002"

app = FastAPI(title="CIH Wallet API - SANDBOX MOCK", version="2.0.20-mock")


# ---------------------------------------------------------------------------
# In-memory state
# ---------------------------------------------------------------------------
class State:
    def __init__(self) -> None:
        self.contracts: dict[str, dict] = {}  # contractId -> wallet
        self.by_phone: dict[tuple[str, str], str] = {}  # (kind, phone) -> contractId
        self.pending_clients: dict[str, dict] = {}  # precreate token -> data
        self.pending_merchants: dict[str, dict] = {}  # ME token -> data
        self.simulations: dict[str, dict] = {}  # referenceId/token -> simulation
        self.transactions: dict[str, dict] = {}  # referenceId -> final status
        self.seq = 0

    def next_id(self, n: int = 10) -> str:
        self.seq += 1
        return f"{random.randint(10 ** (n - 1), 10 ** n - 1)}"


S = State()


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def clean_phone(p: str | None) -> str:
    return (p or "").strip().lstrip("+").replace(" ", "")


def redact(p: str) -> str:
    p = clean_phone(p)
    return p[:4] + "XXXX" + p[-4:] if len(p) >= 8 else "XXXX"


def to_dec(v) -> Decimal:
    try:
        return Decimal(str(v).strip().replace(",", "."))
    except (InvalidOperation, AttributeError):
        raise HTTPException(400, detail={"code": "INVALID_AMOUNT", "message": f"Invalid amount {v!r}"})


def fmt_comma(d: Decimal) -> str:
    # The doc shows balances with a comma decimal ("12556,88"); reproduce it so clients parse both.
    return f"{d:.2f}".replace(".", ",")


def pick(body: dict, *names, default=None):
    """Case-insensitive lookup accepting documented typos (Amout, clentNote) and correct spellings."""
    lower = {k.lower(): v for k, v in body.items()}
    for n in names:
        if n.lower() in lower and lower[n.lower()] not in (None, ""):
            return lower[n.lower()]
    return default


def create_wallet(kind: str, phone: str, first: str, last: str, balance: Decimal = Decimal("0"),
                  contract_id: str | None = None, label: str | None = None) -> dict:
    cid = contract_id or f"LAN{datetime.now().strftime('%y%m%d')}{S.next_id(9)}"
    w = {
        "contractId": cid, "kind": kind, "phone": clean_phone(phone), "firstName": first, "lastName": last,
        "balance": balance, "level": "000", "rib": f"8537802{random.randint(10**16, 10**17 - 1)}",
        "label": label or f"{first} {last}".strip(), "operations": [],
    }
    S.contracts[cid] = w
    S.by_phone[(kind, w["phone"])] = cid
    return w


def seed() -> None:
    S.__init__()
    create_wallet("merchant", CIH_COLLECTION_PHONE, "CIH", "COLLECTION", Decimal("0"),
                  contract_id="LANCIHCOLLECT0001", label="CIH_COLLECTION")
    create_wallet("merchant", CIH_DISBURSEMENT_PHONE, "CIH", "DISBURSEMENT", Decimal("1000000"),
                  contract_id="LANCIHDISBURSE001", label="CIH_DISBURSEMENT")


seed()


def record(w: dict, op_type: str, amount: Decimal, note: str, counterpart: str, ref: str, sign: str) -> None:
    w["operations"].insert(0, {
        "amount": f"{amount:.2f}", "Fees": "0", "beneficiaryFirstName": None, "beneficiaryLastName": None,
        "beneficiaryRIB": None, "clientNote": note, "contractId": w["contractId"], "currency": "MAD",
        "date": datetime.now().strftime("%m/%d/%Y %I:%M:%S %p"), "dateToCompare": "0001-01-01T00:00:00Z",
        "frais": [], "numTel": None, "operation": None, "referenceId": ref, "sign": sign,
        "srcDestNumber": counterpart, "status": "000", "totalAmount": f"{amount:.2f}", "totalFrai": "0.00",
        "type": op_type, "isCanceled": False, "isTierCashIn": False,
    })


def move(src: dict | None, dst: dict | None, amount: Decimal, op_type: str, note: str, ref: str) -> None:
    if src is not None:
        if src["balance"] < amount:
            raise HTTPException(400, detail={"code": "INSUFFICIENT_FUNDS", "message": "Solde insuffisant"})
        src["balance"] -= amount
        record(src, op_type, amount, note, dst["phone"] if dst else "", ref, "-")
    if dst is not None:
        dst["balance"] += amount
        record(dst, op_type, amount, note, src["phone"] if src else "", ref, "+")
    S.transactions[ref] = {"statusCode": "000", "referenceId": ref, "transactionType": op_type,
                           "dateCreate": now_iso(), "transactionReference": ref}


def get_contract(cid: str) -> dict:
    w = S.contracts.get(cid)
    if not w:
        raise HTTPException(400, detail={"code": "CONTRACT_NOT_FOUND", "message": f"Unknown contractId {cid}"})
    return w


def find_by_phone(phone: str, kinds=("client", "merchant")) -> dict:
    for k in kinds:
        cid = S.by_phone.get((k, clean_phone(phone)))
        if cid:
            return S.contracts[cid]
    raise HTTPException(400, detail={"code": "PHONE_NOT_FOUND", "message": f"No wallet for {redact(phone)}"})


def check_otp(otp) -> None:
    if str(otp or "").strip() != OTP:
        raise HTTPException(400, detail={"code": "OTP_INVALID", "message": "OTP invalide"})


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    # TODO(CIH-doc): the Wallet doc lists 400/500 codes without an error body; we use the BaaS envelope.
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "ERROR", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content={"error": {**detail, "requestId": uuid.uuid4().hex[:12]}})


# ---------------------------------------------------------------------------
# OAuth2
# ---------------------------------------------------------------------------
@app.post("/invoke/pub.apigateway.oauth2/getAccessToken")
async def token(request: Request):
    form = await request.form()
    if not form.get("client_id") or not form.get("client_secret"):
        raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "client credentials required"})
    return {"access_token": uuid.uuid4().hex + uuid.uuid4().hex, "token_type": "Bearer", "expires_in": 3600,
            "scope": form.get("scope") or "WalletScope"}


def auth(authorization: str | None = Header(default=None)) -> None:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, detail={"code": "UNAUTHORIZED", "message": "Bearer token required"})


A = [Depends(auth)]


# ---------------------------------------------------------------------------
# 1.0 client wallet
# ---------------------------------------------------------------------------
@app.post("/1.0/wallet", dependencies=A)
async def wallet_state(request: Request, state: str):
    body = await request.json()
    if state == "precreate":
        phone = clean_phone(body.get("phoneNumber"))
        if not phone:
            raise HTTPException(400, detail={"code": "VALIDATION_ERROR", "message": "phoneNumber required"})
        tok = f"TR{datetime.now().strftime('%y%m%d')}{S.next_id(10)}"
        S.pending_clients[tok] = body
        return {"result": {
            "activityArea": None, "addressLine1": body.get("clientAddress", ""), "agenceId": "211", "channelId": "P",
            "dateOfBirth": body.get("dateOfBirth", ""), "distributeurId": "000104", "email": body.get("email", ""),
            "firstName": body.get("clientFirstName", ""), "gender": body.get("gender", ""), "institutionId": "0001",
            "lastName": body.get("clientLastName", ""), "level": None, "mobileNumber": phone, "otp": None,
            "productId": "000", "productTypeId": "000", "provider": body.get("phoneOperator", "IAM"),
            "token": tok,
        }}
    if state == "activate":
        tok = str(body.get("token", "")).strip()
        check_otp(body.get("otp"))
        data = S.pending_clients.pop(tok, None)
        if not data:
            raise HTTPException(400, detail={"code": "TOKEN_INVALID", "message": "Unknown precreate token"})
        phone = clean_phone(data.get("phoneNumber"))
        existing = S.by_phone.get(("client", phone))
        w = S.contracts[existing] if existing else create_wallet(
            "client", phone, data.get("clientFirstName", ""), data.get("clientLastName", ""))
        log.info("activated client wallet %s for %s", w["contractId"], redact(phone))
        return {"result": {"contractId": w["contractId"], "reference": "", "level": w["level"], "rib": w["rib"]}}
    raise HTTPException(400, detail={"code": "VALIDATION_ERROR", "message": f"Unknown state {state}"})


@app.get("/1.0/wallet/balance", dependencies=A)
def balance(contractid: str):
    w = get_contract(contractid)
    return {"result": {"balance": [{"value": fmt_comma(w["balance"])}]}}


@app.get("/1.0/wallet/operations", dependencies=A)
def operations(contractid: str, PageNumber: int = 1):
    w = get_contract(contractid)
    size = 20
    ops = w["operations"]
    total_page = max(1, (len(ops) + size - 1) // size)
    page = ops[(PageNumber - 1) * size: PageNumber * size]
    return {"result": [{**o, "totalPage": total_page} for o in page]}


@app.post("/1.0/wallet/pro/qrcode/dynamic", dependencies=A)
async def qr_dynamic(request: Request):
    body = await request.json()
    phone = clean_phone(body.get("phoneNumber"))
    amount = to_dec(body.get("amount"))
    tok = datetime.now().strftime("%d%m%Y%H%M%S") + S.next_id(7)
    # EMVCo-like payload (simplified). MCC 5912 = drug stores and pharmacies.
    binary = (f"000201010212{len(tok):02d}{tok}52045912530350454{len(f'{amount:.2f}'):02d}{amount:.2f}"
              f"5802MA59{min(len(phone), 25):02d}{phone[:25]}6007MOROCCO")
    try:
        import qrcode

        img = qrcode.make(binary)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()
    except Exception:  # pragma: no cover - qrcode is optional
        b64 = ""
    return {"result": {"phoneNumber": phone, "reference": "", "token": tok, "base64Content": b64,
                       "binaryContent": binary}}


def tm_result(amount: Decimal, note: str, ref: str, merchant: dict) -> dict:
    return {"result": {
        "amount": f"{amount:.2f}".rstrip("0").rstrip("."), "beneficiaryFirstName": merchant["firstName"],
        "beneficiaryLastName": merchant["lastName"], "beneficiaryRIB": None, "clientNote": note, "contractId": None,
        "currency": None, "date": None, "dateToCompare": "0001-01-01T00:00:00Z", "frais": [], "numTel": None,
        "operation": None, "referenceId": ref, "sign": None, "srcDestNumber": None, "status": None,
        "totalAmount": f"{amount:.2f}", "totalFrai": "0", "type": "TM", "isCanceled": False, "isTierCashIn": False,
        "feeDetails": None, "token": None, "optFieldOutput1": None, "optFieldOutput2": None, "cardId": None,
        "isSwitch": False,
    }}


@app.post("/1.0/wallet/Transfer/WalletToMerchant", dependencies=A)
async def wallet_to_merchant(request: Request, step: str):
    body = await request.json()
    if step == "simulation":
        client = get_contract(pick(body, "clientContractId"))
        merchant = find_by_phone(pick(body, "merchantPhoneNumber"), kinds=("merchant",))
        amount = to_dec(pick(body, "Amout", "Amount"))  # documented typo "Amout" accepted, plus correct spelling
        note = pick(body, "clientNote", default="")
        ref = S.next_id(10)
        S.simulations[ref] = {"kind": "W2M", "client": client["contractId"], "merchant": merchant["contractId"],
                              "amount": amount, "note": note}
        if str(note).startswith("INSURETK_REPAY"):
            log.info("repayment debit %s: would use the debit authorisation in production", ref)
        return tm_result(amount, note, ref, merchant)
    if step == "confirmation":
        ref = str(pick(body, "ReferenceId", default=""))
        sim = S.simulations.get(ref)
        if not sim or sim["kind"] != "W2M":
            raise HTTPException(400, detail={"code": "REFERENCE_NOT_FOUND", "message": "Unknown ReferenceId"})
        check_otp(pick(body, "OTP"))
        client, merchant = S.contracts[sim["client"]], S.contracts[sim["merchant"]]
        move(client, merchant, sim["amount"], "TM", sim["note"], ref)
        S.simulations.pop(ref)
        log.info("W2M %s %.2f MAD %s -> %s", ref, sim["amount"], redact(client["phone"]), merchant["label"])
        return {"result": {"item1": {"creditAmounts": None, "debitAmounts": None, "depot": None, "retrait": None,
                                     "value": f"{client['balance']:.3f}", "transactionId": ref, "cardId": None,
                                     "optFieldOutput2": None, "optFieldOutput1": None, "transactionReference": ref,
                                     "amount": None, "token": None, "fee": None, "feeDetails": None},
                           "item2": "000", "item3": "Successful"}}
    raise HTTPException(400, detail={"code": "VALIDATION_ERROR", "message": f"Unknown step {step}"})


@app.post("/1.0/wallet/walletToMerchant/cash/out/otp", dependencies=A)
@app.post("/1.0/wallet/transfer/wallet/otp", dependencies=A)
async def send_otp(request: Request):
    body = await request.json()
    log.info("OTP sent to %s (sandbox OTP is %s)", redact(body.get("phoneNumber", "")), OTP)
    return {"result": [{"codeOtp": OTP}]}


@app.post("/1.0/wallet/transfer/wallet", dependencies=A)
async def wallet_to_wallet(request: Request, step: str):
    body = await request.json()
    if step == "simulation":
        src = get_contract(pick(body, "contractId"))
        dst = find_by_phone(pick(body, "destinationPhone"), kinds=("client",))
        amount = to_dec(pick(body, "amout", "amount"))  # documented typo "amout"
        note = pick(body, "clentNote", "clientNote", default="")  # documented typo "clentNote"
        ref = S.next_id(10)
        S.simulations[ref] = {"kind": "W2W", "src": src["contractId"], "dst": dst["contractId"], "amount": amount,
                              "note": note}
        return {"result": {"amount": f"{amount:.2f}", "Fees": "0.0", "beneficiaryFirstName": dst["firstName"],
                           "beneficiaryLastName": dst["lastName"], "beneficiaryRIB": None, "clientNote": note,
                           "contractId": None, "date": None, "dateToCompare": "0001-01-01T00:00:00Z", "frais": [],
                           "numTel": None, "operation": None, "referenceId": ref, "sign": None,
                           "srcDestNumber": None, "status": None, "totalAmount": f"{amount:.2f}",
                           "totalFrai": "0.00", "type": "TT", "isCanceled": False, "isTierCashIn": False}}
    if step == "confirmation":
        ref = str(pick(body, "referenceId", default=""))
        sim = S.simulations.get(ref)
        if not sim or sim["kind"] != "W2W":
            raise HTTPException(400, detail={"code": "REFERENCE_NOT_FOUND", "message": "Unknown referenceId"})
        check_otp(pick(body, "otp"))
        src, dst = S.contracts[sim["src"]], S.contracts[sim["dst"]]
        move(src, dst, sim["amount"], "TT", sim["note"], ref)
        S.simulations.pop(ref)
        return {"result": {"item1": {"creditAmounts": None, "debitAmounts": None, "depot": None, "retrait": None,
                                     "value": f"{src['balance']:.3f}"}, "item2": "000", "item3": "Successful"}}
    raise HTTPException(400, detail={"code": "VALIDATION_ERROR", "message": f"Unknown step {step}"})


# ---------------------------------------------------------------------------
# 2.0 merchants, cash-in, status
# ---------------------------------------------------------------------------
@app.post("/2.0/merchants", dependencies=A)
async def merchant_creation(request: Request):
    body = await request.json()
    phone = clean_phone(pick(body, "MobileNumber"))
    if not phone:
        raise HTTPException(400, detail={"code": "VALIDATION_ERROR", "message": "MobileNumber required"})
    tok = f"ME{datetime.now().strftime('%y%m%d')}{S.next_id(10)}"
    S.pending_merchants[tok] = body
    return {"result": {"token": tok}}


@app.post("/2.0/merchant/activate", dependencies=A)
async def merchant_activation(request: Request):
    body = await request.json()
    check_otp(pick(body, "Otp"))
    data = S.pending_merchants.pop(str(pick(body, "Token", default="")), None)
    if not data:
        raise HTTPException(400, detail={"code": "TOKEN_INVALID", "message": "Unknown merchant token"})
    phone = clean_phone(pick(data, "MobileNumber"))
    existing = S.by_phone.get(("merchant", phone))
    w = S.contracts[existing] if existing else create_wallet(
        "merchant", phone, pick(data, "CompanyName", default="Merchant"), pick(data, "LastName", default=""),
        label=pick(data, "CompanyName", default="Merchant"))
    return {"result": {"contractId": w["contractId"]}}


@app.post("/2.0/merchant/cash/in/simulation", dependencies=A)
async def merchant_cash_in_sim(request: Request):
    body = await request.json()
    w = get_contract(pick(body, "ContractId"))
    amount = to_dec(pick(body, "Amount"))
    tok = uuid.uuid4().hex.upper()
    S.simulations[tok] = {"kind": "MCI", "dst": w["contractId"], "amount": amount}
    return {"result": {"fee": "0.00", "feeDetail": "[]", "token": tok, "amountToCollect": float(amount),
                       "cardId": w["contractId"], "transactionId": datetime.now().strftime("%Y%m%d%H%M%S") + S.next_id(7),
                       "benFirstName": w["firstName"], "benLastName": w["lastName"]}}


@app.post("/2.0/merchant/cash/in/confirmation", dependencies=A)
async def merchant_cash_in_conf(request: Request):
    body = await request.json()
    tok = str(pick(body, "Token", default=""))
    sim = S.simulations.get(tok)
    if not sim or sim["kind"] != "MCI":
        raise HTTPException(400, detail={"code": "TOKEN_INVALID", "message": "Unknown token"})
    if to_dec(pick(body, "Amount")) != sim["amount"]:
        raise HTTPException(400, detail={"code": "AMOUNT_MISMATCH", "message": "Amount differs from simulation"})
    ref = S.next_id(10)
    # The advance is funded from CIH's disbursement wallet (CIH is the lender).
    funding = S.contracts["LANCIHDISBURSE001"]
    move(funding, S.contracts[sim["dst"]], sim["amount"], "MCI", "CIH advance disbursement", ref)
    S.simulations.pop(tok)
    return {"result": {"fee": "0.00", "feeDetails": "", "token": tok, "amount": float(sim["amount"]),
                       "transactionReference": ref, "optFieldOutput1": "", "optFieldOutput2": "",
                       "cardId": sim["dst"]}}


@app.post("/2.0/transfer/cash/in/simulation", dependencies=A)
async def cash_in_v2_sim(request: Request):
    body = await request.json()
    cid = pick(body, "contractId")
    w = S.contracts.get(cid) if cid else None
    if w is None:
        w = find_by_phone(pick(body, "phoneNumber"), kinds=("client",))
    amount = to_dec(pick(body, "amount"))
    fees = to_dec(pick(body, "fees", default="0"))
    tok = uuid.uuid4().hex.upper()
    S.simulations[tok] = {"kind": "CI2", "dst": w["contractId"], "amount": amount, "fees": fees,
                          "note": pick(body, "clientNote", default="")}
    # Doc 3.29.1 shows this response without the {"result": ...} envelope; reproduced as documented.
    return {"fee": f"{fees:.2f}", "feeDetail": "", "token": tok, "amountToCollect": float(amount), "isTier": True,
            "cardId": w["contractId"], "transactionId": S.next_id(10), "benFirstName": w["firstName"],
            "benLastName": w["lastName"]}


@app.post("/2.0/transfer/cash/in/confirmation", dependencies=A)
async def cash_in_v2_conf(request: Request):
    body = await request.json()
    tok = str(pick(body, "token", default=""))
    sim = S.simulations.get(tok)
    if not sim or sim["kind"] != "CI2":
        raise HTTPException(400, detail={"code": "TOKEN_INVALID", "message": "Unknown token"})
    ref = S.next_id(10)
    move(None, S.contracts[sim["dst"]], sim["amount"], "CI2", sim["note"], ref)
    S.simulations.pop(tok)
    return {"fee": f"{sim['fees']:.0f}", "feeDetails": None, "token": tok, "amount": float(sim["amount"]),
            "transactionReference": ref, "optFieldOutput1": None, "optFieldOutput2": None, "cardId": sim["dst"]}


@app.post("/2.0/transaction/status", dependencies=A)
async def tx_status(request: Request):
    body = await request.json()
    ref = str(body.get("referenceId", ""))
    tx = S.transactions.get(ref)
    if not tx:
        return {"statusCode": "404", "referenceId": ref, "transactionType": None, "dateCreate": None,
                "transactionReference": None}
    return tx


@app.post("/2.0/transaction/reconciliation/j1", dependencies=A)
async def reconciliation(request: Request):
    body = await request.json()
    day = str(body.get("date", ""))
    data = [t for t in S.transactions.values() if str(t["dateCreate"]).startswith(day)]
    return {"result": {"totalCount": len(data), "data": data}}


# ---------------------------------------------------------------------------
# Mock-only helpers (not part of the CIH API)
# ---------------------------------------------------------------------------
@app.get("/mock/wallets")
def mock_wallets():
    return [{"contractId": w["contractId"], "kind": w["kind"], "label": w["label"], "phone": redact(w["phone"]),
             "balance": f"{w['balance']:.2f}"} for w in S.contracts.values()]


@app.post("/mock/reset")
def mock_reset():
    seed()
    return {"ok": True}


@app.get("/health")
def health():
    return {"ok": True, "service": "wallet-mock", "wallets": len(S.contracts)}
