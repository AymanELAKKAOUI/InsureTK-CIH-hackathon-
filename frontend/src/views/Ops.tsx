import { useQuery } from "@tanstack/react-query";
import { api, mad, pct, type Advance } from "../api";
import { Badge, Card, ScoreBar, Stat } from "../components/ui";

type Kpis = {
  lender: string; advancesCount: number; disbursedTotal: string; outstanding: string; repaidTotal: string;
  feesEarnedByCih: string; inInstalments: number; inInstalmentsAmount: string; reviewQueue: number;
  defaulted: number; averageScore: number | null; expectedLossTotal: string;
};
type Model = { available: boolean; metrics: { p_accept: { auc: number; brier: number }; expected_refund: { mae_mad: number }; expected_days: { mae_days: number }; dataset: { rows: number } } | null };

export default function Ops() {
  const kpis = useQuery({ queryKey: ["kpis"], queryFn: () => api.get<Kpis>("/ops/kpis"), refetchInterval: 1500 });
  const advs = useQuery({ queryKey: ["advances"], queryFn: () => api.get<Advance[]>("/ops/advances"), refetchInterval: 1500 });
  const model = useQuery({ queryKey: ["model"], queryFn: () => api.get<Model>("/ops/model") });
  const k = kpis.data;
  const review = advs.data?.filter((a) => a.status === "REVIEW") ?? [];
  const book = advs.data?.filter((a) => a.status !== "REVIEW" && a.status !== "QUOTED") ?? [];

  return (
    <div className="space-y-6">
      <div className="flex items-baseline justify-between">
        <h1 className="text-2xl font-extrabold">CIH risk view <span className="text-base font-medium text-slate-500">· internal to CIH, never shared across pharmacies</span></h1>
        {model.data?.metrics && (
          <div className="text-sm text-slate-500">
            Model on {model.data.metrics.dataset.rows.toLocaleString()} synthetic claims · AUC <b>{model.data.metrics.p_accept.auc.toFixed(3)}</b> · Brier <b>{model.data.metrics.p_accept.brier.toFixed(3)}</b> · refund MAE <b>{model.data.metrics.expected_refund.mae_mad} MAD</b>
          </div>
        )}
      </div>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <Stat label="Outstanding" value={mad(k?.outstanding)} sub={`${k?.advancesCount ?? 0} advances funded`} />
        <Stat label="Repaid to CIH" value={mad(k?.repaidTotal)} sub={`fees ${mad(k?.feesEarnedByCih)}`} tone="brand" />
        <Stat label="In instalments" value={k?.inInstalments ?? "–"} sub={mad(k?.inInstalmentsAmount)} tone="amber" />
        <Stat label="Review queue" value={k?.reviewQueue ?? "–"} sub="anomaly or low score" tone="fuchsia" />
        <Stat label="Average score" value={k?.averageScore?.toFixed(2) ?? "–"} sub="p(accept)" />
        <Stat label="Expected loss" value={mad(k?.expectedLossTotal)} sub="(1−p)·(1−0.8)·principal" />
      </div>

      <Card title="Advances" right={<span className="text-xs text-slate-500">Lender: CIH · live</span>}>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
                <th className="py-2">#</th><th>Patient</th><th>Pharmacy</th><th>Class</th><th className="text-right">Principal</th><th className="text-right">Fee</th>
                <th className="px-2 text-right">Rate</th><th className="px-2">Score</th><th>Top reasons</th><th className="text-right">Exp. loss</th><th className="text-right">Owed</th><th className="text-right">Status</th>
              </tr>
            </thead>
            <tbody>
              {book.map((a) => (
                <tr key={a.id} className="border-t border-slate-100 align-top">
                  <td className="py-2.5 font-semibold">{a.id}</td>
                  <td>{a.patient.firstName}<div className="text-xs text-slate-400">{a.patient.phone}</div></td>
                  <td className="text-xs">{a.pharmacy.name}</td>
                  <td className="text-xs">{a.drugClass}</td>
                  <td className="text-right tabular-nums">{mad(a.principal)}</td>
                  <td className="text-right tabular-nums">{mad(a.fee)}</td>
                  <td className="text-right">{pct(a.annualRate)}</td>
                  <td><ScoreBar p={a.pAccept} /></td>
                  <td className="max-w-[280px] text-xs text-slate-600">{a.reasons.map((r) => <div key={r}>{r}</div>)}</td>
                  <td className="text-right tabular-nums">{mad(a.expectedLoss)}</td>
                  <td className="text-right tabular-nums font-semibold">{mad(a.owed)}</td>
                  <td className="text-right"><Badge status={a.status} />
                    {a.claimDecision && <div className="mt-1 text-[11px] text-slate-500">CNSS {a.claimDecision}{a.claimReason ? ` · ${a.claimReason}` : ""}</div>}
                    {a.instalments.length > 0 && <div className="mt-1 text-[11px] text-slate-500">{a.instalments.filter((i) => i.status === "PAID").length}/{a.instalments.length} paid</div>}
                  </td>
                </tr>
              ))}
              {!book.length && <tr><td colSpan={12} className="py-6 text-center text-slate-400">No advances yet. Run story A from the Demo control tab.</td></tr>}
            </tbody>
          </table>
        </div>
      </Card>

      <Card title={<>Review queue <span className="ml-1 text-base text-fuchsia-700">({review.length})</span></>}>
        {review.length ? review.map((a) => (
          <div key={a.id} className="flex flex-wrap items-start justify-between gap-4 border-t border-slate-100 py-3 first:border-0">
            <div>
              <div className="font-semibold">Sale #{a.saleId} · {a.patient.firstName} · {a.drugClass} · {mad(a.total)}</div>
              <div className="text-sm text-slate-600">Advance 0 · patient paid full price</div>
            </div>
            <div className="max-w-xl text-sm">{a.reasons.map((r) => <div key={r} className={r.startsWith("ANOMALY") ? "font-semibold text-fuchsia-800" : "text-slate-600"}>{r}</div>)}</div>
            <ScoreBar p={a.pAccept} />
          </div>
        )) : <div className="text-sm text-slate-400">Empty.</div>}
      </Card>
    </div>
  );
}
