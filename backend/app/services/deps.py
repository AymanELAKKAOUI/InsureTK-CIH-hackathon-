"""Client singletons. Tests can swap them with set_clients()."""
from __future__ import annotations

from app.clients.baas import BaasClient
from app.clients.cnss import CnssClient
from app.clients.wallet import WalletClient

_clients: dict = {}


def _get(name: str, factory):
    # Build each client once: an httpx.Client costs ~0.4 s on Windows (SSL context).
    if name not in _clients:
        _clients[name] = factory()
    return _clients[name]


def wallet() -> WalletClient:
    return _get("wallet", WalletClient)


def baas() -> BaasClient:
    return _get("baas", BaasClient)


def cnss() -> CnssClient:
    return _get("cnss", CnssClient)


def set_clients(**kw) -> None:
    _clients.update(kw)
