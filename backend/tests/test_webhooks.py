"""M5: HMAC verification with the documented test vector (BaaS doc 7.3)."""
import json

from app.config import ROOT_DIR
from app.webhooks import parse_signature_header, sign, verify_signature

SECRET = "whsec_sandbox_9f2c4e7a1b"
T = 1796402462
EXPECTED = "4bc03ceb91ba5f0cb6989a5db0689a6f077ae9542dba4c832cccb280c82872b6"


def raw_body() -> bytes:
    data = json.loads((ROOT_DIR / "docs" / "cih" / "webhook-exemple.json").read_text(encoding="utf-8"))
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()


def test_documented_vector():
    assert sign(SECRET, T, raw_body()) == EXPECTED


def test_verify_with_tolerance_disabled():
    header = f"t={T},v1={EXPECTED}"
    assert verify_signature(raw_body(), header, [SECRET], tolerance=0)


def test_stale_timestamp_rejected():
    header = f"t={T},v1={EXPECTED}"
    assert not verify_signature(raw_body(), header, [SECRET], tolerance=300, now=T + 301)
    assert verify_signature(raw_body(), header, [SECRET], tolerance=300, now=T + 299)


def test_tampered_body_or_wrong_secret_rejected():
    header = f"t={T},v1={EXPECTED}"
    assert not verify_signature(raw_body() + b" ", header, [SECRET], tolerance=0)
    assert not verify_signature(raw_body(), header, ["whsec_other"], tolerance=0)
    assert not verify_signature(raw_body(), "garbage", [SECRET], tolerance=0)


def test_header_parsing():
    assert parse_signature_header(f"t={T},v1=abc") == (T, "abc")
