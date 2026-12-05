// Thin typed wrapper over the InsureTK backend (proxied at /api by Vite).

export class ApiError extends Error {
  constructor(public status: number, public body: unknown) {
    super(typeof body === "object" && body && "detail" in body ? String((body as any).detail)
      : typeof body === "object" && body && "error" in body ? `${(body as any).error.code}: ${(body as any).error.message}`
      : `HTTP ${status}`);
  }
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/api${path}`, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await r.text();
  const data = text ? JSON.parse(text) : null;
  if (!r.ok) throw new ApiError(r.status, data);
  return data as T;
}

export const api = {
  get: <T,>(p: string) => req<T>("GET", p),
  post: <T,>(p: string, b?: unknown) => req<T>("POST", p, b ?? {}),
  del: <T,>(p: string) => req<T>("DELETE", p),
};

export type Advance = {
  id: number; saleId: number; lender: string; status: string; decision: string;
  principal: string; fee: string; annualRate: string | null; expectedDays: number;
  pAccept: number; anomaly: boolean; reasons: string[]; expectedRefund: string; modelExpectedRefund: string | null;
  expectedLoss: string; claimNumber: string | null; claimDecision: string | null; claimReason: string | null; refundAmount: string | null;
  repaidPrincipal: string; repaidFee: string; owed: string; total: string; patientShare: string; drugClass: string;
  saleStatus: string; patient: { id: number; firstName: string; phone: string };
  pharmacy: { id: number; name: string };
  instalments: { seq: number; amount: string; dueAt: string; status: string }[];
  createdAt: string; updatedAt: string;
};

export type Quote = {
  saleId: number; advanceId: number; status: string; decision: string; total: string; patientShare: string;
  advance: string; fee: string; annualRate: string | null; expectedDays: number; totalToRepay: string;
  expectedRefund: string; modelExpectedRefund: string; pAccept: number; anomaly: boolean; reasons: string[];
  reason: string; lender: string; drugClass: string;
  patient: { id: number; firstName: string; phone: string };
  creditLine: { status: string; limit: string; used: string };
};

export type Confirm = {
  saleId: number; status: string; advanceStatus: string; claimNumber: string | null;
  qr: { base64Png: string; payload: string }; pharmacyReceived: string;
  timeline: { step: string; amount?: string; ref?: string; detail?: string }[];
};

export type PublicConfig = {
  lender: string; creditLineLimit: string; maxAnnualRate: string; instalmentMonths: number;
  policy: { minP: string; advanceShare: string; annualRate: string; decision: string }[];
  drugClasses: { code: string; label: string; chronic: boolean; high_price: boolean; refund_rate: string }[];
  preferScenarios: string[];
  insurers: string[]; eligibleInsurers: string[];
};

export type PatientView = {
  id: number; firstName: string; phone: string; walletContractId: string; walletBalance: string | null;
  insurer: string; consentId: string | null; deleted: boolean;
  eligibility: string; eligibilityMessage: string | null; insurerMemberRef: string | null;
  creditLine: { status: string; limit: string; used: string; available: string; lender: string } | null;
  advances: Advance[];
  repayments: { advanceId: number; amount: string; toPrincipal: string; toFee: string; source: string; walletRef: string; at: string }[];
};

export const mad = (v: string | number | null | undefined) =>
  v === null || v === undefined ? "–" : `${Number(v).toLocaleString("fr-MA", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} MAD`;

export const pct = (v: string | number | null | undefined) =>
  v === null || v === undefined ? "–" : `${(Number(v) * 100).toFixed(0)}%`;
