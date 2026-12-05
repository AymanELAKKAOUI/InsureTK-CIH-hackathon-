// Patient onboarding with the insurer eligibility check (layer 1): only members of a partner insurer
// with open rights get a health credit line. Everyone else keeps paying full price, as today.
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type PublicConfig } from "../api";
import { Badge, Btn, Card, ErrorNote, Sandbox } from "../components/ui";

type Form = { phone: string; firstName: string; lastName: string; insurer: string; immatriculation: string; cin: string; birthDate: string };
type Preset = Form & { label: string };
type Result = { id: number; firstName: string; insurer: string; eligibility: string; eligibilityMessage: string;
  creditLine: { status: string; limit: string } | null };

const EMPTY: Form = { phone: "2126", firstName: "", lastName: "", insurer: "CNSS", immatriculation: "", cin: "", birthDate: "" };

export default function Onboarding() {
  const qc = useQueryClient();
  const [form, setForm] = useState<Form>(EMPTY);
  const cfg = useQuery({ queryKey: ["config"], queryFn: () => api.get<PublicConfig>("/config/public") });
  const presets = useQuery({ queryKey: ["onboarding-presets"], queryFn: () => api.get<Preset[]>("/demo/onboarding-presets"), staleTime: Infinity });
  const submit = useMutation({ mutationFn: () => api.post<Result>("/patients/onboard", form), onSuccess: () => qc.invalidateQueries() });
  const set = (k: keyof Form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const partner = cfg.data?.eligibleInsurers?.includes(form.insurer);
  const r = submit.data;
  const input = "mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5";

  return (
    <Card title="Patient onboarding · insurer eligibility" right={<Sandbox label="Mock insurer check" />}>
      <div className="mb-3 flex flex-wrap gap-2 text-sm">
        <span className="text-slate-500">Try:</span>
        {presets.data?.map((p) => (
          <button key={p.phone} className="rounded-lg border border-slate-300 px-2 py-1 font-semibold text-slate-700 hover:bg-slate-50"
            onClick={() => { const { label: _l, ...f } = p; setForm(f); submit.reset(); }}>{p.label}</button>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3 text-sm md:grid-cols-4">
        <label>First name<input className={input} value={form.firstName} onChange={set("firstName")} /></label>
        <label>Last name<input className={input} value={form.lastName} onChange={set("lastName")} /></label>
        <label>Phone<input className={input} value={form.phone} onChange={set("phone")} /></label>
        <label>Insurer<select className={input} value={form.insurer} onChange={set("insurer")}>
          {(cfg.data?.insurers ?? ["CNSS"]).map((i) => <option key={i} value={i}>{i.replace("_", " ")}{cfg.data?.eligibleInsurers?.includes(i) ? " · partner" : ""}</option>)}
        </select></label>
        <label>AMO registration no.<input className={input} value={form.immatriculation} onChange={set("immatriculation")} disabled={!partner} /></label>
        <label>CIN<input className={input} value={form.cin} onChange={set("cin")} /></label>
        <label>Birth date<input type="date" className={input} value={form.birthDate} onChange={set("birthDate")} /></label>
        <div className="flex items-end"><Btn onClick={() => submit.mutate()} disabled={submit.isPending}>Onboard & verify</Btn></div>
      </div>
      <p className="mt-2 text-xs text-slate-500">
        With the patient's consent, InsureTK asks the insurer to confirm the registration number matches this CIN, last name
        and birth date. The insurer answers yes or no. We keep the registration number to file claims, never the CIN or birth date.
      </p>
      <ErrorNote error={submit.error} />
      {r && (
        <div className={`mt-3 rounded-xl border px-4 py-3 text-sm ${r.eligibility === "VERIFIED" ? "border-emerald-200 bg-emerald-50" : "border-red-200 bg-red-50"}`}>
          <div className="flex items-center gap-2 font-bold">{r.firstName} · <Badge status={r.eligibility} /></div>
          <div>{r.eligibilityMessage}.</div>
          <div className="mt-1">{r.creditLine ? <>Health credit line opened: <b>{r.creditLine.limit} MAD</b> ({r.creditLine.status}).</>
            : <>No credit line. At the pharmacy this patient pays full price, as today.</>}</div>
        </div>
      )}
    </Card>
  );
}
