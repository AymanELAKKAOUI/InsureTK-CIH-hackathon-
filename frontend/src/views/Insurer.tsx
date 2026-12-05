// Insurer back-office (CNSS / AMO). SIMULATED: talks only to our mock insurer on :4030 via /insurer.
// It sees claims (member, pharmacy, drug class, price, prescription) and never CIH's advance, fee or credit line.
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, mad } from "../api";
import { Badge, Btn, Card, ErrorNote, Sandbox, Stat } from "../components/ui";

async function ins<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/insurer${path}`, {
    method, headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await r.text();
  const data = text ? JSON.parse(text) : null;
  if (!r.ok) throw new ApiError(r.status, data);
  return data as T;
}

type Check = { code: string; label: string; ok: boolean; reason: string | null; detail?: string | null };
type Claim = {
  claimNumber: string; claimId: string; patientRef: string; status: string; receivedAt: string;
  items: { drugClass: string; price: string; quantity: number }[];
  prescriptionDate: string | null; docsComplete: boolean; pharmacyRef: string | null; pharmacyName: string | null;
  decision: string | null; refundAmount: string | null; reasonCode: string | null; reasonLabel: string | null;
  comment: string | null; agent?: string; walletReference: string | null; payoutAccount: string | null;
  member: { immatriculation: string; regime: string; status: string };
  checks: Check[]; tariff: { lines: { drugClass: string; price: string; baseRemboursement: string; rate: string; refund: string }[]; base: string; refund: string };
  suggestion: { decision: string; refundAmount: string; reasonCode: string | null };
  history: { at: string; event: string; by: string; detail: string }[];
};
type Stats = { received: number; toReview: number; awaitingPayment: number; awaitingPaymentAmount: string; paid: number; paidAmount: string; rejected: number; rejectionRate: number | null; avgDecisionHours: number | null };
type Run = { runId: string; at: string; count: number; total: string; paid: string[]; failed: unknown[] };
type Member = { patientRef: string; immatriculation: string; firstName: string; lastName: string; regime: string; status: string; since: string; closedReason: string | null };
type Reason = { code: string; label: string };

const CLAIM_STYLE: Record<string, string> = {
  RECEIVED: "bg-slate-100 text-slate-700", IN_REVIEW: "bg-indigo-100 text-indigo-800",
  APPROVED: "bg-sky-100 text-sky-800", PAID: "bg-emerald-100 text-emerald-800", REJECTED: "bg-red-100 text-red-800",
};
const ClaimBadge = ({ s }: { s: string }) => <span className={`rounded-md px-2 py-0.5 text-xs font-bold ${CLAIM_STYLE[s] ?? ""}`}>{s.replace("_", " ")}</span>;
const time = (iso: string) => new Date(iso).toLocaleString("fr-MA", { dateStyle: "short", timeStyle: "short" });
const FILTERS = ["", "RECEIVED", "IN_REVIEW", "APPROVED", "PAID", "REJECTED"];

export default function Insurer() {
  const qc = useQueryClient();
  const [filter, setFilter] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["insurer"] });

  const stats = useQuery({ queryKey: ["insurer", "stats"], queryFn: () => ins<Stats>("GET", "/backoffice/stats"), refetchInterval: 3000 });
  const claims = useQuery({ queryKey: ["insurer", "claims", filter], queryFn: () => ins<Claim[]>("GET", `/backoffice/claims${filter ? `?status=${filter}` : ""}`), refetchInterval: 3000 });
  const runs = useQuery({ queryKey: ["insurer", "runs"], queryFn: () => ins<Run[]>("GET", "/backoffice/payment-runs"), refetchInterval: 5000 });
  const members = useQuery({ queryKey: ["insurer", "members"], queryFn: () => ins<Member[]>("GET", "/backoffice/members"), refetchInterval: 5000 });
  const reasons = useQuery({ queryKey: ["insurer", "reasons"], queryFn: () => ins<Reason[]>("GET", "/backoffice/reasons"), staleTime: Infinity });

  const payRun = useMutation({ mutationFn: () => ins<Run>("POST", "/backoffice/payment-runs"), onSuccess: () => { refresh(); qc.invalidateQueries(); } });
  const memberStatus = useMutation({
    mutationFn: (m: Member) => ins("POST", `/backoffice/members/${m.patientRef}/status`,
      { status: m.status === "ACTIVE" ? "CLOSED" : "ACTIVE", reason: m.status === "ACTIVE" ? "Cotisations non à jour (démo)" : null }),
    onSuccess: refresh,
  });
  const s = stats.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-teal-200 bg-teal-50 px-5 py-3 text-sm text-teal-900">
        <span className="text-base font-bold">Portail assureur · CNSS / AMO</span>
        <Sandbox label="Mock insurer" />
        <span>The insurer sees claims only: member, pharmacy, drug class, price, prescription. It never sees CIH's advance, fee or credit line.</span>
      </div>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        <Stat label="Claims to review" value={s?.toReview ?? "…"} sub={`${s?.received ?? 0} received in total`} tone="brand" />
        <Stat label="Approved, awaiting payment" value={s?.awaitingPayment ?? "…"} sub={s ? mad(s.awaitingPaymentAmount) : ""} tone="amber" />
        <Stat label="Paid refunds" value={s ? mad(s.paidAmount) : "…"} sub={`${s?.paid ?? 0} claims`} />
        <Stat label="Rejection rate" value={s?.rejectionRate == null ? "n/a" : `${Math.round(s.rejectionRate * 100)}%`} sub={`${s?.rejected ?? 0} rejected`} tone="fuchsia" />
        <Stat label="Avg decision time" value={s?.avgDecisionHours == null ? "n/a" : `${s.avgDecisionHours} h`} sub="received → decided" />
      </div>

      <div className="grid gap-6 xl:grid-cols-[1.15fr_1fr]">
        <Card title="Claims queue (télétransmission)" right={
          <select value={filter} onChange={(e) => setFilter(e.target.value)} className="rounded-lg border border-slate-300 px-2 py-1 text-sm">
            {FILTERS.map((f) => <option key={f} value={f}>{f ? f.replace("_", " ") : "All statuses"}</option>)}
          </select>}>
          <ErrorNote error={claims.error} />
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-xs uppercase text-slate-500">
                <tr><th className="py-2">Claim</th><th>Member</th><th>Pharmacy</th><th>Class</th><th className="text-right">Amount</th><th className="text-right">Refund</th><th>Status</th></tr>
              </thead>
              <tbody>
                {claims.data?.map((c) => (
                  <tr key={c.claimNumber} onClick={() => setSelected(c.claimNumber)}
                    className={`cursor-pointer border-t border-slate-100 hover:bg-slate-50 ${selected === c.claimNumber ? "bg-teal-50" : ""}`}>
                    <td className="py-2 font-mono text-xs">{c.claimNumber}<div className="text-slate-400">{time(c.receivedAt)}</div></td>
                    <td className="font-mono text-xs">{c.member.immatriculation}</td>
                    <td className="text-xs">{c.pharmacyName ?? c.pharmacyRef ?? "—"}</td>
                    <td className="text-xs">{c.items.map((i) => i.drugClass).join(", ")}</td>
                    <td className="text-right tabular-nums">{mad(c.items.reduce((a, i) => a + Number(i.price) * i.quantity, 0))}</td>
                    <td className="text-right tabular-nums">{c.refundAmount ? mad(c.refundAmount) : <span className="text-slate-400">{mad(c.tariff.refund)}*</span>}</td>
                    <td><ClaimBadge s={c.status} /></td>
                  </tr>
                ))}
                {claims.data?.length === 0 && <tr><td colSpan={7} className="py-6 text-center text-slate-500">No claims yet. Run a story from Demo control.</td></tr>}
              </tbody>
            </table>
            <div className="mt-2 text-xs text-slate-500">* tariff amount, not yet decided</div>
          </div>
        </Card>

        {selected ? <ClaimDetail number={selected} reasons={reasons.data ?? []} onDone={refresh} />
          : <Card title="Claim file"><div className="py-10 text-center text-slate-500">Select a claim to open its file.</div></Card>}
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Refund payment runs" right={<Btn onClick={() => payRun.mutate()} disabled={payRun.isPending || !s?.awaitingPayment}>
          Run payment batch ({s?.awaitingPayment ?? 0})</Btn>}>
          <ErrorNote error={payRun.error} />
          <p className="mb-3 text-sm text-slate-600">Approved claims are paid in a batch to the insured's registered wallet (CIH Wallet Cash IN V2). The pharmacy-side system is notified once paid.</p>
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase text-slate-500"><tr><th className="py-2">Run</th><th>At</th><th className="text-right">Claims</th><th className="text-right">Total</th></tr></thead>
            <tbody>
              {runs.data?.map((r) => (
                <tr key={r.runId} className="border-t border-slate-100"><td className="py-2 font-mono text-xs">{r.runId}</td><td className="text-xs">{time(r.at)}</td>
                  <td className="text-right">{r.count}{r.failed.length ? <span className="text-red-600"> ({r.failed.length} failed)</span> : null}</td>
                  <td className="text-right tabular-nums font-semibold">{mad(r.total)}</td></tr>
              ))}
              {runs.data?.length === 0 && <tr><td colSpan={4} className="py-4 text-center text-slate-500">No payment run yet.</td></tr>}
            </tbody>
          </table>
        </Card>

        <Card title="Member registry (AMO rights)">
          <ErrorNote error={memberStatus.error} />
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase text-slate-500"><tr><th className="py-2">Immatriculation</th><th>Member</th><th>Regime</th><th>Member since</th><th>Rights</th><th /></tr></thead>
            <tbody>
              {members.data?.map((m) => (
                <tr key={m.patientRef} className="border-t border-slate-100">
                  <td className="py-2 font-mono text-xs">{m.immatriculation}</td><td>{m.firstName} {m.lastName}</td><td>{m.regime}</td><td className="text-xs">{m.since}</td>
                  <td><span className={`rounded-md px-2 py-0.5 text-xs font-bold ${m.status === "ACTIVE" ? "bg-emerald-100 text-emerald-800" : "bg-red-100 text-red-800"}`}>{m.status === "ACTIVE" ? "OPEN" : "CLOSED"}</span>
                    {m.closedReason && <div className="text-xs text-slate-500">{m.closedReason}</div>}</td>
                  <td className="text-right"><Btn tone="ghost" onClick={() => memberStatus.mutate(m)} disabled={memberStatus.isPending}>{m.status === "ACTIVE" ? "Close rights" : "Reopen"}</Btn></td>
                </tr>
              ))}
              {members.data?.length === 0 && <tr><td colSpan={6} className="py-4 text-center text-slate-500">No members yet.</td></tr>}
            </tbody>
          </table>
          <p className="mt-3 text-xs text-slate-500">Closing rights makes the next coverage check fail, so InsureTK will not advance anything for that member.</p>
        </Card>
      </div>
    </div>
  );
}

function ClaimDetail({ number, reasons, onDone }: { number: string; reasons: Reason[]; onDone: () => void }) {
  const qc = useQueryClient();
  const claim = useQuery({ queryKey: ["insurer", "claim", number], queryFn: () => ins<Claim>("POST", `/backoffice/claims/${number}/open`), refetchInterval: 4000 });
  const c = claim.data;
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  useEffect(() => { setAmount(""); setReason(""); setComment(""); }, [number]);
  useEffect(() => { if (c && !amount) { setAmount(c.suggestion.refundAmount !== "0.00" ? c.suggestion.refundAmount : c.tariff.refund); setReason(c.suggestion.reasonCode ?? ""); } }, [c]); // eslint-disable-line react-hooks/exhaustive-deps

  const review = useMutation({
    mutationFn: (decision: string) => ins<Claim>("POST", `/backoffice/claims/${number}/review`, {
      decision, refundAmount: decision === "REJECT" ? null : amount, reasonCode: reason || null, comment: comment || null, agent: "agent.ifrane" }),
    onSuccess: () => { onDone(); qc.invalidateQueries(); },
  });
  if (!c) return <Card title="Claim file"><ErrorNote error={claim.error} />Loading…</Card>;
  const open = c.status === "RECEIVED" || c.status === "IN_REVIEW";
  const total = c.items.reduce((a, i) => a + Number(i.price) * i.quantity, 0);

  return (
    <Card title={<span className="font-mono">{c.claimNumber}</span>} right={<ClaimBadge s={c.status} />}>
      <div className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm">
        <div><span className="text-slate-500">Member</span> <b className="font-mono">{c.member.immatriculation}</b> · {c.member.regime}</div>
        <div><span className="text-slate-500">Pharmacy</span> <b>{c.pharmacyName ?? "—"}</b> <span className="font-mono text-xs">{c.pharmacyRef}</span></div>
        <div><span className="text-slate-500">Prescription</span> {c.prescriptionDate ?? "—"}</div>
        <div><span className="text-slate-500">Pays to</span> {c.payoutAccount ?? "—"}</div>
        <div className="col-span-2 text-xs text-slate-500">Sender reference {c.claimId} · drug class only, no medicine name or diagnosis</div>
      </div>

      <h3 className="mt-4 mb-1 text-sm font-bold text-slate-700">Automatic checks</h3>
      <ul className="space-y-1 text-sm">
        {c.checks.map((k) => (
          <li key={k.code} className="flex items-center gap-2">
            <span className={`grid h-5 w-5 place-items-center rounded-full text-xs font-bold text-white ${k.ok ? "bg-emerald-500" : "bg-red-500"}`}>{k.ok ? "✓" : "✗"}</span>
            {k.label}{!k.ok && <span className="text-xs font-semibold text-red-700">{k.reason}{k.detail ? ` (${k.detail})` : ""}</span>}
          </li>
        ))}
      </ul>

      <h3 className="mt-4 mb-1 text-sm font-bold text-slate-700">Tariff (synthetic sandbox rates)</h3>
      <table className="w-full text-sm">
        <thead className="text-left text-xs uppercase text-slate-500"><tr><th>Class</th><th className="text-right">Price</th><th className="text-right">Base</th><th className="text-right">Rate</th><th className="text-right">Refund</th></tr></thead>
        <tbody>
          {c.tariff.lines.map((l, i) => (
            <tr key={i} className="border-t border-slate-100"><td>{l.drugClass}</td><td className="text-right tabular-nums">{mad(l.price)}</td>
              <td className="text-right tabular-nums">{mad(l.baseRemboursement)}</td><td className="text-right">{Math.round(Number(l.rate) * 100)}%</td>
              <td className="text-right tabular-nums font-semibold">{mad(l.refund)}</td></tr>
          ))}
          <tr className="border-t border-slate-300 font-bold"><td>Total</td><td className="text-right tabular-nums">{mad(total)}</td><td /><td /><td className="text-right tabular-nums">{mad(c.tariff.refund)}</td></tr>
        </tbody>
      </table>

      {open ? (
        <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4">
          <div className="mb-2 text-sm">Suggested: <b>{c.suggestion.decision}</b>{c.suggestion.reasonCode && <> · {c.suggestion.reasonCode}</>}</div>
          <div className="grid grid-cols-2 gap-3 text-sm">
            <label>Refund amount (MAD)<input value={amount} onChange={(e) => setAmount(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5 tabular-nums" /></label>
            <label>Reason code<select value={reason} onChange={(e) => setReason(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5">
              <option value="">None</option>{reasons.map((r) => <option key={r.code} value={r.code}>{r.code} · {r.label}</option>)}</select></label>
            <label className="col-span-2">Comment<input value={comment} onChange={(e) => setComment(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5" placeholder="Visible in the claim history" /></label>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <Btn onClick={() => review.mutate("ACCEPT")} disabled={review.isPending}>Approve</Btn>
            <Btn tone="amber" onClick={() => review.mutate("PARTIAL")} disabled={review.isPending}>Approve partially</Btn>
            <Btn tone="red" onClick={() => review.mutate("REJECT")} disabled={review.isPending}>Reject</Btn>
          </div>
          <p className="mt-2 text-xs text-slate-500">Approving at a different amount than the tariff counts as partial. Approved claims are paid at the next payment run; rejections are notified at once.</p>
          <ErrorNote error={review.error} />
        </div>
      ) : (
        <div className="mt-4 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm">
          Decision <Badge status={c.decision ?? ""} /> · refund <b>{mad(c.refundAmount ?? "0")}</b>
          {c.reasonCode && <> · {c.reasonCode}: {c.reasonLabel}</>}{c.comment && <div className="mt-1 text-slate-600">“{c.comment}”</div>}
          {c.walletReference && <div className="mt-1 font-mono text-xs text-slate-500">Wallet transfer {c.walletReference}</div>}
        </div>
      )}

      <h3 className="mt-4 mb-1 text-sm font-bold text-slate-700">History</h3>
      <ol className="space-y-1 text-xs">
        {c.history.map((h, i) => <li key={i}><span className="text-slate-500">{time(h.at)}</span> · <b>{h.event}</b> · {h.by}{h.detail && <> · {h.detail}</>}</li>)}
      </ol>
    </Card>
  );
}
