import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, mad, pct, type Advance, type Confirm, type PublicConfig, type Quote } from "../api";
import { Badge, Btn, Card, ErrorNote, Sandbox, ScoreBar } from "../components/ui";

type Dashboard = {
  pharmacy: { id: number; name: string; city: string };
  merchantWalletBalance: string | null;
  today: { salesCount: number; salesTotal: string; fromPatients: string; advancesFromCih: string };
  sales: { id: number; total: string; patientShare: string; advance: string; drugClass: string; status: string }[];
  cashForecast: { startingBalance: string; points: { periodStart: string; expected: string; low: string; high: string }[]; alerts: { message: string }[] } | null;
  cashForecastError: string | null;
  invoiceAdvances: { id: number; insurer: string; invoiceNumber: string; invoiceAmount: string; advancedAmount: string; fees: string; status: string }[];
};

const STEPS = [
  { key: "QR_GENERATED", label: "QR for the patient's share" },
  { key: "PATIENT_PAID_SHARE", label: "Patient paid their share" },
  { key: "CIH_DISBURSED_ADVANCE", label: "CIH paid the advance to the pharmacy" },
  { key: "CLAIM_SUBMITTED", label: "Claim filed with CNSS" },
  { key: "REFUND", label: "CNSS refund received" },
  { key: "REPAID", label: "CIH repaid automatically" },
];

export default function Counter() {
  const qc = useQueryClient();
  const cfg = useQuery({ queryKey: ["config"], queryFn: () => api.get<PublicConfig>("/config/public") });
  const pharmacies = useQuery({ queryKey: ["pharmacies"], queryFn: () => api.get<{ id: number; name: string }[]>("/pharmacies") });
  const patients = useQuery({ queryKey: ["patients"], queryFn: () => api.get<{ id: number; firstName: string; phone: string }[]>("/patients") });
  const pharmacyId = pharmacies.data?.[0]?.id;
  const dash = useQuery({
    queryKey: ["dashboard", pharmacyId], enabled: !!pharmacyId, refetchInterval: 2500,
    queryFn: () => api.get<Dashboard>(`/pharmacies/${pharmacyId}/dashboard`),
  });

  const [total, setTotal] = useState("800");
  const [drug, setDrug] = useState("CARDIO_CHRONIC");
  const [phone, setPhone] = useState("212661234567");
  const [docs, setDocs] = useState(true);
  const [days, setDays] = useState(2);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [confirm, setConfirm] = useState<Confirm | null>(null);

  const adv = useQuery({
    queryKey: ["advance", quote?.advanceId], enabled: !!quote && !!confirm, refetchInterval: 1500,
    queryFn: () => api.get<Advance>(`/ops/advances/${quote!.advanceId}`),
  });

  useEffect(() => { setConfirm(null); }, [quote?.saleId]);

  const quoteM = useMutation({
    mutationFn: () => api.post<Quote>("/sales/quote", { pharmacyId, patientPhone: phone, total, drugClass: drug, docsComplete: docs, daysSincePrescription: days }),
    onSuccess: (q) => { setQuote(q); qc.invalidateQueries(); },
  });
  const confirmM = useMutation({
    mutationFn: () => api.post<Confirm>(`/sales/${quote!.saleId}/confirm`),
    onSuccess: (c) => { setConfirm(c); qc.invalidateQueries(); },
  });

  const done = new Set(confirm?.timeline.map((t) => t.step));
  if (adv.data?.refundAmount && Number(adv.data.refundAmount) > 0) done.add("REFUND");
  if (adv.data?.status === "REPAID") done.add("REPAID");

  return (
    <div className="grid gap-6 lg:grid-cols-[1.25fr_1fr]">
      <div className="space-y-6">
        <Card title="New sale" right={<span className="text-sm text-slate-500">{dash.data?.pharmacy.name ?? "…"}</span>}>
          <div className="grid gap-4 sm:grid-cols-3">
            <label className="block">
              <span className="text-sm font-semibold text-slate-600">Amount (MAD)</span>
              <input value={total} onChange={(e) => setTotal(e.target.value)} inputMode="decimal"
                className="mt-1 w-full rounded-xl border border-slate-300 px-4 py-3 text-2xl font-bold tabular-nums focus:border-brand-500 focus:outline-none" />
            </label>
            <label className="block">
              <span className="text-sm font-semibold text-slate-600">Drug class <span className="font-normal text-slate-400">(never the medicine name)</span></span>
              <select value={drug} onChange={(e) => setDrug(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-3.5 text-base focus:border-brand-500 focus:outline-none">
                {cfg.data?.drugClasses.map((d) => <option key={d.code} value={d.code}>{d.label}{d.high_price ? " · high price" : ""}</option>)}
              </select>
            </label>
            <label className="block">
              <span className="text-sm font-semibold text-slate-600">Patient phone</span>
              <input value={phone} onChange={(e) => setPhone(e.target.value)} list="patients"
                className="mt-1 w-full rounded-xl border border-slate-300 px-4 py-3 text-lg tabular-nums focus:border-brand-500 focus:outline-none" />
              <datalist id="patients">{patients.data?.map((p) => <option key={p.id} value={p.phone}>{p.firstName}</option>)}</datalist>
            </label>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-6 text-sm text-slate-600">
            <label className="flex items-center gap-2"><input type="checkbox" checked={docs} onChange={(e) => setDocs(e.target.checked)} className="h-4 w-4" /> Prescription documents complete</label>
            <label className="flex items-center gap-2">Prescription age
              <input type="number" min={0} value={days} onChange={(e) => setDays(Number(e.target.value))} className="w-16 rounded-lg border border-slate-300 px-2 py-1" /> days</label>
            <Btn size="lg" className="ml-auto" onClick={() => quoteM.mutate()} disabled={!pharmacyId || quoteM.isPending}>
              {quoteM.isPending ? "Checking coverage & scoring…" : "Check & quote"}
            </Btn>
          </div>
          <ErrorNote error={quoteM.error} />
        </Card>

        {quote && (
          <Card title={<>Quote <span className="ml-2 align-middle"><Badge status={quote.decision} /></span></>}
            right={<span className="text-sm text-slate-500">Sale #{quote.saleId}</span>}>
            {quote.decision === "REVIEW" ? (
              <div className="rounded-2xl bg-fuchsia-50 p-6">
                <div className="text-3xl font-extrabold text-fuchsia-800">Patient pays {mad(quote.patientShare)}</div>
                <div className="mt-2 text-lg text-fuchsia-900">No advance today: sale held for review. The patient pays as usual.</div>
                <div className="mt-1 text-sm text-fuchsia-800">{quote.reason}</div>
              </div>
            ) : (
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="rounded-2xl bg-slate-900 p-6 text-white">
                  <div className="text-sm uppercase tracking-wide text-slate-300">Patient pays now</div>
                  <div className="text-5xl font-black tabular-nums">{mad(quote.patientShare)}</div>
                </div>
                <div className="rounded-2xl bg-brand-600 p-6 text-white">
                  <div className="text-sm uppercase tracking-wide text-brand-100">CIH pays the pharmacy now</div>
                  <div className="text-5xl font-black tabular-nums">{mad(quote.advance)}</div>
                </div>
              </div>
            )}
            <div className="mt-5 grid gap-x-8 gap-y-2 text-sm sm:grid-cols-2">
              <Row k="Sale total" v={mad(quote.total)} />
              <Row k="Expected AMO refund" v={<>{mad(quote.expectedRefund)} <span className="text-slate-400">(model {mad(quote.modelExpectedRefund)})</span></>} />
              <Row k="Fee (paid by the patient from the refund)" v={mad(quote.fee)} />
              <Row k="Equivalent annual rate" v={quote.annualRate ? pct(quote.annualRate) : "–"} />
              <Row k="Expected days to refund" v={`${quote.expectedDays} days`} />
              <Row k="Repaid automatically to CIH" v={mad(quote.totalToRepay)} />
              <Row k="Acceptance probability" v={<ScoreBar p={quote.pAccept} />} />
              <Row k="Credit line" v={`${quote.creditLine.status} · ${mad(quote.creditLine.used)} used / ${mad(quote.creditLine.limit)}`} />
            </div>
            <ul className="mt-4 space-y-1 text-sm">
              {quote.reasons.map((r) => <li key={r} className={`rounded-lg px-3 py-1.5 ${r.startsWith("ANOMALY") ? "bg-fuchsia-50 font-semibold text-fuchsia-800" : "bg-slate-50 text-slate-700"}`}>{r}</li>)}
            </ul>
            {!confirm && (
              <div className="mt-5 flex items-center gap-3">
                <Btn size="lg" onClick={() => confirmM.mutate()} disabled={confirmM.isPending}>
                  {confirmM.isPending ? "Processing…" : quote.decision === "REVIEW" ? "Patient pays full price" : "Patient accepts · generate QR & pay"}
                </Btn>
                <span className="text-xs text-slate-500">Fee and annual rate are shown to the patient before they accept.</span>
              </div>
            )}
            <ErrorNote error={confirmM.error} />
          </Card>
        )}

        {confirm && (
          <Card title="Payment & status" right={<Sandbox label="Wallet + CNSS mocks" />}>
            <div className="grid gap-6 sm:grid-cols-[220px_1fr]">
              <div className="text-center">
                {confirm.qr.base64Png
                  ? <img alt="Dynamic QR for the patient's share" src={`data:image/png;base64,${confirm.qr.base64Png}`} className="mx-auto w-52 rounded-xl border border-slate-200" />
                  : <div className="grid h-52 place-items-center rounded-xl bg-slate-100 text-slate-500">QR</div>}
                <div className="mt-2 text-sm font-semibold">{mad(quote?.patientShare)} · MCC 5912</div>
              </div>
              <ol className="space-y-2">
                {STEPS.filter((s) => quote?.decision !== "REVIEW" || s.key.startsWith("QR") || s.key.startsWith("PATIENT")).map((s) => {
                  const ok = done.has(s.key);
                  return (
                    <li key={s.key} className={`flex items-center gap-3 rounded-xl px-4 py-2.5 ${ok ? "bg-emerald-50" : "bg-slate-50"}`}>
                      <span className={`grid h-7 w-7 place-items-center rounded-full text-sm font-bold ${ok ? "bg-emerald-500 text-white" : "bg-slate-200 text-slate-500"}`}>{ok ? "✓" : "…"}</span>
                      <span className={`text-base ${ok ? "font-semibold text-emerald-900" : "text-slate-500"}`}>{s.label}</span>
                    </li>
                  );
                })}
              </ol>
            </div>
            <div className="mt-4 flex flex-wrap items-center gap-3 rounded-xl bg-slate-50 px-4 py-3 text-base">
              Pharmacy received <b className="tabular-nums">{mad(confirm.pharmacyReceived)}</b>
              {adv.data && <><span className="text-slate-400">·</span> Advance <Badge status={adv.data.status} /></>}
              {adv.data?.status === "IN_INSTALMENTS" && <span className="text-sm text-amber-800">Claim rejected: {adv.data.instalments.length} monthly instalments of {mad(adv.data.instalments[0]?.amount)}</span>}
            </div>
          </Card>
        )}
      </div>

      <div className="space-y-6">
        <Card title="Today at the pharmacy" right={<span className="text-xs text-slate-500">Only this pharmacy's own sales</span>}>
          <div className="grid grid-cols-2 gap-3">
            <Mini label="Sales" value={dash.data?.today.salesCount ?? "–"} />
            <Mini label="Total sold" value={mad(dash.data?.today.salesTotal)} />
            <Mini label="Paid by patients" value={mad(dash.data?.today.fromPatients)} />
            <Mini label="Advanced by CIH" value={mad(dash.data?.today.advancesFromCih)} accent />
          </div>
          <div className="mt-3 flex items-center justify-between text-sm text-slate-600">
            Merchant wallet balance <span className="flex items-center gap-2 font-bold tabular-nums text-slate-900">{mad(dash.data?.merchantWalletBalance)} <Sandbox /></span>
          </div>
        </Card>
        <Card title="Recent sales">
          <table className="w-full text-sm">
            <thead><tr className="text-left text-slate-500"><th className="py-1">#</th><th>Class</th><th className="text-right">Total</th><th className="text-right">CIH advance</th><th className="text-right">Status</th></tr></thead>
            <tbody>
              {dash.data?.sales.slice(0, 8).map((s) => (
                <tr key={s.id} className="border-t border-slate-100">
                  <td className="py-1.5">{s.id}</td><td className="text-xs">{s.drugClass}</td>
                  <td className="text-right tabular-nums">{mad(s.total)}</td><td className="text-right tabular-nums">{mad(s.advance)}</td>
                  <td className="text-right"><Badge status={s.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <Card title="Cash forecast · 30 days" right={<Sandbox label="BaaS insights" />}>
          {dash.data?.cashForecast ? <Forecast f={dash.data.cashForecast} /> : <div className="text-sm text-slate-500">{dash.data?.cashForecastError ?? "Loading…"}</div>}
        </Card>
        {!!dash.data?.invoiceAdvances.length && (
          <Card title="Invoice advances (tiers payant)" right={<Sandbox label="BaaS financing" />}>
            {dash.data.invoiceAdvances.map((i) => (
              <div key={i.id} className="flex items-center justify-between border-t border-slate-100 py-2 text-sm first:border-0">
                <span>{i.invoiceNumber} · {i.insurer}</span>
                <span className="tabular-nums">{mad(i.invoiceAmount)} → <b>{mad(i.advancedAmount)}</b> (fee {mad(i.fees)})</span>
                <Badge status={i.status} />
              </div>
            ))}
          </Card>
        )}
      </div>
    </div>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return <div className="flex items-center justify-between gap-4 border-b border-slate-100 py-1.5"><span className="text-slate-500">{k}</span><span className="font-semibold tabular-nums">{v}</span></div>;
}

function Mini({ label, value, accent }: { label: string; value: React.ReactNode; accent?: boolean }) {
  return <div className={`rounded-xl p-3 ${accent ? "bg-brand-50" : "bg-slate-50"}`}><div className="text-xs text-slate-500">{label}</div><div className={`text-xl font-extrabold tabular-nums ${accent ? "text-brand-700" : ""}`}>{value}</div></div>;
}

function Forecast({ f }: { f: NonNullable<Dashboard["cashForecast"]> }) {
  const max = Math.max(...f.points.map((p) => Number(p.high)), Number(f.startingBalance));
  return (
    <div>
      <div className="flex h-36 gap-3">
        {f.points.map((p) => (
          <div key={p.periodStart} className="flex flex-1 flex-col items-center gap-1">
            <div className="relative w-full flex-1">
              <div className="absolute bottom-0 w-full rounded-t-md bg-brand-100" style={{ height: `${(Number(p.high) / max) * 100}%` }} />
              <div className="absolute bottom-0 w-full rounded-t-md bg-brand-500" style={{ height: `${(Number(p.expected) / max) * 100}%` }} />
            </div>
            <div className="text-[11px] text-slate-500">{p.periodStart.slice(5)}</div>
          </div>
        ))}
      </div>
      {f.alerts.map((a) => <div key={a.message} className="mt-2 rounded-lg bg-amber-50 px-3 py-1.5 text-xs text-amber-800">{a.message}</div>)}
    </div>
  );
}
