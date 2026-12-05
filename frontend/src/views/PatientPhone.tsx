import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, mad, pct, type PatientView } from "../api";
import { Badge, Btn, ErrorNote, Sandbox } from "../components/ui";

export default function PatientPhone() {
  const qc = useQueryClient();
  const patients = useQuery({ queryKey: ["patients"], queryFn: () => api.get<{ id: number; firstName: string; phone: string }[]>("/patients") });
  const [pid, setPid] = useState<number | null>(null);
  const id = pid ?? patients.data?.find((p) => p.firstName === "Salma")?.id ?? patients.data?.[0]?.id;
  const view = useQuery({ queryKey: ["patient", id], enabled: !!id, refetchInterval: 1500, queryFn: () => api.get<PatientView>(`/patients/${id}`) });
  const [lang, setLang] = useState<"fr" | "ar">("fr");
  const [showOffer, setShowOffer] = useState(false);
  const offer = useQuery({ queryKey: ["offer", id, lang], enabled: !!id && showOffer, queryFn: () => api.get<{ text: string; status: string }>(`/patients/${id}/offer?lang=${lang}`) });

  const pay = useMutation({ mutationFn: (saleId: number) => api.post(`/sales/${saleId}/confirm`), onSuccess: () => qc.invalidateQueries() });
  const family = useMutation({ mutationFn: () => api.post(`/patients/${id}/family-pot`, { fromPhone: "212663456789", amount: "200" }), onSuccess: () => qc.invalidateQueries() });
  const erase = useMutation({ mutationFn: () => api.del(`/patients/${id}/data`), onSuccess: () => { setPid(null); qc.invalidateQueries(); } });

  const v = view.data;
  const pending = v?.advances.find((a) => a.saleStatus === "QUOTED");
  const active = v?.advances.filter((a) => ["CLAIM_SUBMITTED", "IN_INSTALMENTS", "DISBURSED"].includes(a.status)) ?? [];

  return (
    <div className="flex flex-col items-center gap-4 lg:flex-row lg:items-start lg:justify-center">
      <div className="w-full max-w-xs space-y-3 lg:mt-10">
        <div className="text-sm font-semibold text-slate-600">Show phone of</div>
        <div className="flex flex-wrap gap-2">
          {patients.data?.map((p) => (
            <button key={p.id} onClick={() => setPid(p.id)} className={`rounded-xl px-4 py-2 font-semibold ${p.id === id ? "bg-brand-600 text-white" : "bg-white text-slate-700 shadow-sm"}`}>{p.firstName}</button>
          ))}
        </div>
        <p className="text-sm text-slate-500">The patient sees the fee in dirhams and the equivalent annual rate before accepting, in French or Arabic.</p>
      </div>

      <div className="relative w-[400px] max-w-full rounded-[3rem] border-[10px] border-slate-900 bg-slate-900 shadow-2xl">
        <div className="absolute left-1/2 top-2 z-10 h-5 w-28 -translate-x-1/2 rounded-full bg-slate-900" />
        <div className="h-[780px] overflow-y-auto rounded-[2.3rem] bg-slate-50">
          <div className="bg-gradient-to-br from-brand-600 to-brand-700 px-6 pb-6 pt-10 text-white">
            <div className="flex items-center justify-between text-sm text-brand-100">
              <span>CIH wallet · {v?.firstName}</span><Sandbox />
            </div>
            <div className="mt-3 text-sm text-brand-100">Balance</div>
            <div className="text-4xl font-black tabular-nums">{mad(v?.walletBalance)}</div>
          </div>

          <div className="space-y-4 p-4">
            {v && (
              <div className={`rounded-2xl p-3 text-sm shadow-sm ${v.eligibility === "VERIFIED" ? "bg-emerald-50 text-emerald-900" : "bg-red-50 text-red-900"}`}>
                <div className="flex items-center justify-between font-bold">
                  <span>Insurance · {v.insurer.replace("_", " ")}</span>
                  <span>{v.eligibility === "VERIFIED" ? "✓ Verified" : "✗ Not eligible"}</span>
                </div>
                <div className="text-xs">{v.insurerMemberRef ? `Registration ${v.insurerMemberRef} · ` : ""}{v.eligibilityMessage}</div>
                {v.eligibility !== "VERIFIED" && <div className="mt-1 text-xs">No health credit line: pay full price at the pharmacy, as usual.</div>}
              </div>
            )}
            {v?.creditLine && (
              <div className="rounded-2xl bg-white p-4 shadow-sm">
                <div className="flex items-center justify-between">
                  <div className="font-bold">Health credit line</div><Badge status={v.creditLine.status} />
                </div>
                <div className="mt-1 text-xs text-slate-500">Lender: {v.creditLine.lender} Bank</div>
                <div className="mt-3 h-2 overflow-hidden rounded-full bg-slate-200">
                  <div className="h-full bg-brand-500" style={{ width: `${(Number(v.creditLine.used) / Number(v.creditLine.limit)) * 100}%` }} />
                </div>
                <div className="mt-1 flex justify-between text-xs tabular-nums text-slate-600">
                  <span>{mad(v.creditLine.used)} used</span><span>{mad(v.creditLine.available)} available</span>
                </div>
                <button onClick={() => setShowOffer((s) => !s)} className="mt-3 text-sm font-semibold text-brand-700">{showOffer ? "Hide" : "Read"} the offer terms</button>
                {showOffer && (
                  <div className="mt-2">
                    <div className="mb-2 flex gap-1">
                      {(["fr", "ar"] as const).map((l) => (
                        <button key={l} onClick={() => setLang(l)} className={`rounded-lg px-3 py-1 text-xs font-bold ${lang === l ? "bg-slate-900 text-white" : "bg-slate-100"}`}>{l === "fr" ? "Français" : "العربية"}</button>
                      ))}
                    </div>
                    <div dir={lang === "ar" ? "rtl" : "ltr"} className={`max-h-64 overflow-y-auto whitespace-pre-wrap rounded-xl bg-slate-50 p-3 text-xs leading-relaxed text-slate-700 ${lang === "ar" ? "font-ar text-sm" : ""}`}>
                      {offer.data?.text.replace(/[#*_]/g, "") ?? "…"}
                    </div>
                  </div>
                )}
              </div>
            )}

            {pending && (
              <div className="rounded-2xl border-2 border-brand-500 bg-white p-4 shadow-sm">
                <div className="text-sm font-semibold text-brand-700">Pharmacy request · {pending.pharmacy.name}</div>
                <div className="mt-2 text-3xl font-black tabular-nums">{mad(pending.patientShare)}</div>
                <div className="text-sm text-slate-600">is your share of {mad(pending.total)}.</div>
                {Number(pending.principal) > 0 && (
                  <div className="mt-3 rounded-xl bg-brand-50 p-3 text-sm text-brand-900">
                    CIH advances <b>{mad(pending.principal)}</b> of your AMO refund now.<br />
                    Fee <b>{mad(pending.fee)}</b> · annual rate <b>{pct(pending.annualRate)}</b> · about {pending.expectedDays} days.<br />
                    Repaid automatically from your refund.
                  </div>
                )}
                <Btn size="lg" className="mt-3 w-full" onClick={() => pay.mutate(pending.saleId)} disabled={pay.isPending}>
                  {pay.isPending ? "Paying…" : "Accept & pay my share"}
                </Btn>
                <div className="mt-1 text-center text-[11px] text-slate-400">Sandbox OTP 123456 is filled automatically</div>
                <ErrorNote error={pay.error} />
              </div>
            )}

            {active.map((a) => (
              <div key={a.id} className="rounded-2xl bg-white p-4 shadow-sm">
                <div className="flex items-center justify-between"><div className="font-bold">Advance #{a.id}</div><Badge status={a.status} /></div>
                <div className="mt-1 text-sm text-slate-600">{mad(a.principal)} + fee {mad(a.fee)} · still owed <b>{mad(a.owed)}</b></div>
                {a.status === "CLAIM_SUBMITTED" && <div className="mt-1 text-xs text-slate-500">Waiting for your AMO refund (claim {a.claimNumber})</div>}
                {a.instalments.length > 0 && (
                  <div className="mt-2 space-y-1">
                    <div className="text-xs text-slate-500">{a.claimReason ? `Insurer reason: ${a.claimReason.replace(/_/g, " ").toLowerCase()}. ` : ""}Your claim was not fully refunded. No penalty: {a.instalments.length} monthly payments.</div>
                    {a.instalments.map((i) => (
                      <div key={i.seq} className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-1.5 text-sm">
                        <span>Month {i.seq} · {new Date(i.dueAt).toLocaleDateString("fr-MA")}</span>
                        <span className="flex items-center gap-2 tabular-nums">{mad(i.amount)} <Badge status={i.status} /></span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}

            <div className="rounded-2xl bg-white p-4 shadow-sm">
              <div className="font-bold">Family health pot</div>
              <div className="text-sm text-slate-600">Karim can top up your wallet for your medicines.</div>
              <Btn tone="ghost" className="mt-2 w-full" onClick={() => family.mutate()} disabled={family.isPending || v?.firstName === "Karim"}>Karim adds 200 MAD</Btn>
              <ErrorNote error={family.error} />
            </div>

            <div className="rounded-2xl bg-white p-4 shadow-sm">
              <div className="font-bold">Repayment history</div>
              {v?.repayments.length ? v.repayments.map((r, i) => (
                <div key={i} className="mt-2 flex items-center justify-between border-t border-slate-100 pt-2 text-sm">
                  <span>{r.source === "REFUND" ? "From AMO refund" : "Instalment"} · #{r.advanceId}</span>
                  <span className="tabular-nums font-semibold">−{mad(r.amount)}</span>
                </div>
              )) : <div className="mt-1 text-sm text-slate-500">Nothing yet.</div>}
              {v?.advances.filter((a) => a.status === "REPAID" && a.refundAmount).map((a) => (
                <div key={a.id} className="mt-2 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-900">
                  Refund {mad(a.refundAmount)} → CIH {mad(Number(a.repaidPrincipal) + Number(a.repaidFee))} · <b>you keep {mad(Number(a.refundAmount) - Number(a.repaidPrincipal) - Number(a.repaidFee))}</b>
                </div>
              ))}
            </div>

            <div className="rounded-2xl bg-white p-4 text-sm shadow-sm">
              <div className="font-bold">Privacy</div>
              <div className="text-slate-600">We keep a drug class code only, never your medicine or diagnosis.</div>
              <button className="mt-2 font-semibold text-red-600" onClick={() => { if (confirm("Delete my data? Ledger entries required by law are kept, pseudonymised.")) erase.mutate(); }}>
                Delete my data
              </button>
              <ErrorNote error={erase.error} />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
