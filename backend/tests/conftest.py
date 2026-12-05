"""Integration fixture: starts the wallet mock, CNSS mock and backend as real uvicorn processes on test ports,
with a throwaway SQLite DB. BaaS uses Prism if TEST_BAAS_URL points at a running one, else the documented-example
fallback. Works on Windows (no bash)."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
PORTS = {"wallet": 14020, "cnss": 14030, "backend": 18000}


def _wait(url: str, timeout: float = 90) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(url, timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"{url} did not come up")


@pytest.fixture(scope="session")
def stack():
    tmp = tempfile.mkdtemp(prefix="insuretk-test-")
    w, c, b = (f"http://127.0.0.1:{PORTS[k]}" for k in ("wallet", "cnss", "backend"))
    env = {**os.environ,
           "DATABASE_URL": f"sqlite:///{Path(tmp, 'test.db').as_posix()}",
           "WALLET_BASE_URL": w, "WALLET_TOKEN_URL": f"{w}/invoke/pub.apigateway.oauth2/getAccessToken",
           "CNSS_BASE_URL": c, "CNSS_CALLBACK_URL": f"{b}/webhooks/cnss", "BACKEND_PUBLIC_URL": b,
           "BAAS_BASE_URL": os.getenv("TEST_BAAS_URL", "http://127.0.0.1:14010"),
           "BAAS_TOKEN_URL": os.getenv("TEST_BAAS_URL", "http://127.0.0.1:14010")
           + "/invoke/pub.apigateway.oauth2/getAccessToken",
           "BAAS_OFFLINE_FALLBACK": "true", "DEMO_SKIP_OFFER_PERIOD": "true", "WEBHOOK_TOLERANCE_SECONDS": "300"}
    specs = [
        ["-m", "uvicorn", "mocks.wallet.app:app", "--port", str(PORTS["wallet"])],
        ["-m", "uvicorn", "mocks.cnss.app:app", "--port", str(PORTS["cnss"])],
        ["-m", "uvicorn", "app.main:app", "--app-dir", "backend", "--port", str(PORTS["backend"])],
    ]
    logs = [open(Path(tmp, f"proc{i}.log"), "w") for i in range(len(specs))]
    procs = [subprocess.Popen([PY, *s, "--log-level", "warning"], cwd=ROOT, env=env, stdout=lg, stderr=lg)
             for s, lg in zip(specs, logs)]
    try:
        for u in (w, c, b):
            _wait(f"{u}/health")
        yield {"backend": b, "wallet": w, "cnss": c, "logs": tmp}
    finally:
        for p in procs:
            p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
        for lg in logs:
            lg.close()


@pytest.fixture()
def api(stack):
    with httpx.Client(base_url=stack["backend"], timeout=30) as client:
        r = client.post("/demo/reset")
        assert r.status_code == 200, r.text
        yield client


def wait_for(fn, timeout: float = 10.0, interval: float = 0.2):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"condition not met in {timeout}s; last={last}")
