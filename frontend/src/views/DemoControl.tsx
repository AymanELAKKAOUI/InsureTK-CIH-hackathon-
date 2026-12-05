import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, mad, type PublicConfig } from "../api";
import Onboarding from "./Onboarding";
import { Badge, Btn, Card, ErrorNote, Sandbox } from "../components/ui";

type State = { prefer: string | null; clockOffsetDays: number; now: string; baasMode: string; demoSkipOfferPeriod: boolean;
  wallets: { contractId: string; kind: string; label: string; phone: string; balance: string }[] };
type Audit = { id: number; at: string; actor: string; action: string; ref: string; detail: Record<string, unknown> }[];

export default function DemoControl({ onGo }: { onGo: (t: "counter" | "patient" | "ops" | "insurer" | "demo") => void }) {
  const qc = useQueryClient();
  const state = useQuery({ queryKey: ["demo-state"], queryFn: () => api.get<State>("/demo/state"), refetchInterval: 1500 });
  const audit = useQuery({ queryKey: ["audit"], queryFn: () => api.get<Audit>("/demo/audit?limit=40"), refetchInterval: 1500 });
  const cfg = useQuery({ queryKey: ["config"], queryFn: () => api.get<PublicConfig>("/config/public") });
  const [last, setLast] = useState<{ label: string; data: unknown } | null>(null);
  const [preferSel, setPreferSel] = useState("");

  const run = useMutation({
    mutationFn: async ({ label, fn }: { label: string; fn: () => Promise<unknown> }) => ({ label, data: await fn() }),
    onSuccess: (r) => { setLast(r); qc.invalidateQueries(); },
  });
  const act = (label: string, fn: () => Promise<unknown>) => run.mutate({ label, fn });
  const story = (s: string) => api.post(`/demo/story/${s}`, { confirm: true });
  const decide = (decision: string, refundAmount?: string) => api.post("/demo/cnss/decide", { decision, refundAmount });

  return (
    <div className="grid gap-6 xl:grid-cols-[1.2fr_1fr]">
      <div className="space-y-6">
        <Card title="1 · Reset" right={<span className="text-sm text-slate-500">Seeds Pharmacie Al Amal, Salma, Youssef, Karim</span>}>
          <Btn size="lg" tone="slate" disabled={run.isPending} onClick={() => act("Reset & seed", () => api.post("/demo/reset"))}>Reset & seed demo</Btn>
        </Card>

        <Onboarding />

        <Card title="2 · Stories">
          <div className="grid gap-3 sm:grid-cols-2">
            <StoryBtn title="A · Happy path" text="Salma, 800 MAD cardio. She pays 296, CIH pays 504." onClick={() => act("Story A: sale", () => story("A"))} disabled={run.isPending} />
            <StoryBtn title="B · Rejected claim" text="Same sale, then CNSS rejects → 3 × 168.62 MAD." onClick={() => act("Story B: sale + CNSS reject", async () => { const s = await story("B"); const d = await decide("REJECT"); return { s, d }; })} disabled={run.isPending} />
            <StoryBtn title="C · Anomaly" text="Youssef's 4th biotherapy purchase in 7 days → review." onClick={() => act("Story C: anomaly", () => story("C"))} disabled={run.isPending} />
            <StoryBtn title="D · Invoice advance" text="12,000 MAD tiers payant → 80% = 9,600 MAD, fee 144." onClick={() => act("Story D: invoice advance", () => story("D"))} disabled={run.isPending} stretch />
          </div>
          <div className="mt-3 flex flex-wrap gap-2 text-sm">
            <span className="text-slate-500">Show it on:</span>
            <button className="font-semibold text-brand-700" onClick={() => onGo("counter")}>Counter</button>·
            <button className="font-semibold text-brand-700" onClick={() => onGo("patient")}>Patient phone</button>·
            <button className="font-semibold text-brand-700" onClick={() => onGo("ops")}>Ops</button>
          </div>
        </Card>

        <Card title="3 · Mock CNSS decides the latest claim" right={<Sandbox label="Mock insurer" />}>
          <p className="mb-3 text-sm text-slate-600">Shortcut: decide and pay at once. For the realistic flow, open the <button className="font-semibold text-brand-700" onClick={() => onGo("insurer")}>Insurer · CNSS</button> tab: review the claim file, then run the payment batch.</p>
          <div className="flex flex-wrap gap-3">
            <Btn size="lg" onClick={() => act("CNSS accepts", () => decide("ACCEPT"))} disabled={run.isPending}>Accept (refund 560)</Btn>
            <Btn size="lg" tone="amber" onClick={() => act("CNSS partial", () => decide("PARTIAL", "400"))} disabled={run.isPending}>Partial (refund 400)</Btn>
            <Btn size="lg" tone="red" onClick={() => act("CNSS rejects", () => decide("REJECT"))} disabled={run.isPending}>Reject</Btn>
            <Btn size="lg" tone="ghost" onClick={() => act("Clock +30 days", () => api.post("/demo/clock/advance", { days: 30 }))} disabled={run.isPending}>Fast-forward 30 days</Btn>
          </div>
        </Card>

        <Card title="4 · CIH webhooks & BaaS scenarios">
          <div className="flex flex-wrap gap-3">
            <Btn tone="slate" onClick={() => act("Webhook: fresh signature", () => api.post("/demo/webhook/fire", { mode: "fresh" }))}>Fire sample webhook (signed now)</Btn>
            <Btn tone="ghost" onClick={() => act("Webhook: documented test vector", () => api.post("/demo/webhook/fire", { mode: "documented" }))}>Replay documented vector (expect 401)</Btn>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <span className="text-sm font-semibold text-slate-600">BaaS <code>Prefer</code> scenario</span>
            <select value={preferSel} onChange={(e) => setPreferSel(e.target.value)} className="rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm">
              <option value="">None (success)</option>
              {cfg.data?.preferScenarios.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
            <Btn tone="ghost" onClick={() => act("Set Prefer", () => api.post("/demo/prefer", { value: preferSel || null }))}>Apply</Btn>
            <span className="text-sm">Active: <code className="rounded bg-slate-100 px-1.5 py-0.5">{state.data?.prefer ?? "none"}</code></span>
          </div>
        </Card>

        <ErrorNote error={run.error} />
        {last && (
          <Card title={<>Last action · {last.label}</>}>
            <pre className="max-h-72 overflow-auto rounded-xl bg-slate-900 p-4 text-xs text-slate-100">{JSON.stringify(last.data, null, 2)}</pre>
          </Card>
        )}
      </div>

      <div className="space-y-6">
        <Card title="Sandbox state" right={<Sandbox />}>
          <div className="grid grid-cols-2 gap-2 text-sm">
            <div className="text-slate-500">Demo clock</div><div className="font-semibold">{state.data ? new Date(state.data.now).toLocaleDateString("fr-MA") : "–"} (+{state.data?.clockOffsetDays ?? 0} d)</div>
            <div className="text-slate-500">BaaS mode</div><div className="font-semibold">{state.data?.baasMode === "prism" ? "Prism mock (:4010)" : "Offline: documented examples"}</div>
          </div>
          <table className="mt-4 w-full text-sm">
            <thead><tr className="text-left text-xs uppercase text-slate-500"><th className="py-1">Wallet</th><th>Kind</th><th className="text-right">Balance</th></tr></thead>
            <tbody>
              {state.data?.wallets.map((w) => (
                <tr key={w.contractId} className="border-t border-slate-100">
                  <td className="py-1.5 font-medium">{w.label}<div className="text-[11px] text-slate-400">{w.contractId}</div></td>
                  <td><Badge status={w.kind.toUpperCase()} /></td>
                  <td className="text-right font-semibold tabular-nums">{mad(w.balance)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <Card title="Audit trail" right={<span className="text-xs text-slate-500">every state change</span>}>
          <div className="max-h-[520px] space-y-1 overflow-y-auto text-xs">
            {audit.data?.map((e) => (
              <div key={e.id} className="flex gap-2 border-b border-slate-100 py-1">
                <span className="w-16 shrink-0 tabular-nums text-slate-400">{e.at.slice(11, 19)}</span>
                <span className="w-16 shrink-0 font-semibold text-slate-600">{e.actor}</span>
                <span className="font-semibold">{e.action}</span>
                <span className="truncate text-slate-500">{e.ref}</span>
              </div>
            ))}
          </div>
        </Card>
      </div>
    </div>
  );
}

function StoryBtn({ title, text, onClick, disabled, stretch }: { title: string; text: string; onClick: () => void; disabled?: boolean; stretch?: boolean }) {
  return (
    <button onClick={onClick} disabled={disabled}
      className="rounded-2xl border-2 border-slate-200 bg-white p-4 text-left transition hover:border-brand-500 hover:bg-brand-50 disabled:opacity-50">
      <div className="flex items-center gap-2 text-lg font-extrabold">{title}{stretch && <span className="rounded bg-slate-100 px-1.5 text-[10px] font-bold uppercase text-slate-500">stretch</span>}</div>
      <div className="mt-1 text-sm text-slate-600">{text}</div>
    </button>
  );
}
