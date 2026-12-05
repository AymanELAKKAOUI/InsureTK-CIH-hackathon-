# BaaS Pro/TPE mock (Prism, port 4010) - SIMULATED

Prism serves the official contract `docs/cih/baas-pro-tpe-openapi.yaml` from the hackathon pack.
It always answers with the documented example, validates our requests, and supports error
scenarios through the `Prefer: code=<http>, example=<scenario>` header (BaaS doc section 8.3).

```powershell
npm run mock:baas
```

The file is **not** in this repo yet: copy it from the hackathon pack into `docs/cih/`.
We do not hand-write a replacement. Until it is there, the backend's BaaS client answers with
the example responses printed in the BaaS PDF (`backend/app/clients/baas_examples.py`,
switch: `BAAS_OFFLINE_FALLBACK`), and the demo panel shows "Offline: documented examples".
