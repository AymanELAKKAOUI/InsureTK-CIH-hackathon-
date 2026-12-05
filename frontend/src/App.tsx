import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import Counter from "./views/Counter";
import PatientPhone from "./views/PatientPhone";
import Ops from "./views/Ops";
import Insurer from "./views/Insurer";
import DemoControl from "./views/DemoControl";
import { Sandbox } from "./components/ui";

const TABS = [
  { id: "counter", label: "Pharmacy counter" },
  { id: "patient", label: "Patient phone" },
  { id: "ops", label: "Ops · CIH view" },
  { id: "insurer", label: "Insurer · CNSS" },
  { id: "demo", label: "Demo control" },
] as const;
type Tab = (typeof TABS)[number]["id"];

export default function App() {
  const [tab, setTab] = useState<Tab>(() => (localStorage.getItem("tab") as Tab) || "demo");
  const health = useQuery({ queryKey: ["health"], queryFn: () => api.get<{ ok: boolean; model: boolean }>("/health"), refetchInterval: 5000 });
  const go = (t: Tab) => { setTab(t); try { localStorage.setItem("tab", t); } catch { /* ignore */ } };

  return (
    <div className="min-h-full">
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-4 px-6 py-3">
          <div className="flex items-center gap-3">
            <div className="grid h-10 w-10 place-items-center rounded-xl bg-brand-600 text-lg font-black text-white">+</div>
            <div>
              <div className="text-xl font-extrabold leading-tight">InsureTK</div>
              <div className="text-xs text-slate-500">Pay your share today · CIH advances the rest</div>
            </div>
          </div>
          <nav className="ml-4 flex flex-wrap gap-1 rounded-2xl bg-slate-100 p-1">
            {TABS.map((t) => (
              <button key={t.id} onClick={() => go(t.id)}
                className={`rounded-xl px-5 py-2.5 text-base font-semibold transition ${tab === t.id ? "bg-white text-brand-700 shadow" : "text-slate-600 hover:text-slate-900"}`}>
                {t.label}
              </button>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-3 text-sm">
            <span className={`flex items-center gap-1.5 font-medium ${health.data?.ok ? "text-emerald-700" : "text-red-600"}`}>
              <span className={`h-2 w-2 rounded-full ${health.data?.ok ? "bg-emerald-500" : "bg-red-500"}`} />
              {health.data?.ok ? (health.data.model ? "API + model online" : "API online · model not trained") : "API offline"}
            </span>
            <Sandbox label="Sandbox demo" />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-[1400px] px-6 py-6">
        {tab === "counter" && <Counter />}
        {tab === "patient" && <PatientPhone />}
        {tab === "ops" && <Ops />}
        {tab === "insurer" && <Insurer />}
        {tab === "demo" && <DemoControl onGo={go} />}
      </main>
      <footer className="mx-auto max-w-[1400px] px-6 pb-8 text-xs text-slate-500">
        CIH Bank is the lender. InsureTK is the technology layer and never holds funds. All data is synthetic.
        Wallet, BaaS and CNSS calls run against mocks (marked <Sandbox />).
      </footer>
    </div>
  );
}
