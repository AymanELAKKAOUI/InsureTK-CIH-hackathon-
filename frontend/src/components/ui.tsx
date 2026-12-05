import type { ReactNode } from "react";

export function Sandbox({ label = "Sandbox" }: { label?: string }) {
  return (
    <span title="Simulated: runs against a mock, not a live CIH system"
      className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-amber-700">
      <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />{label}
    </span>
  );
}

export function Card({ title, right, children, className = "" }: { title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-2xl border border-slate-200 bg-white p-6 shadow-sm ${className}`}>
      {(title || right) && (
        <header className="mb-4 flex items-center justify-between gap-3">
          <h2 className="text-lg font-bold text-slate-800">{title}</h2>
          <div className="flex items-center gap-2">{right}</div>
        </header>
      )}
      {children}
    </section>
  );
}

const STATUS_STYLE: Record<string, string> = {
  QUOTED: "bg-slate-100 text-slate-700",
  DISBURSED: "bg-sky-100 text-sky-800",
  CLAIM_SUBMITTED: "bg-indigo-100 text-indigo-800",
  REPAID: "bg-emerald-100 text-emerald-800",
  IN_INSTALMENTS: "bg-amber-100 text-amber-800",
  DEFAULTED: "bg-red-100 text-red-800",
  REVIEW: "bg-fuchsia-100 text-fuchsia-800",
  PAID: "bg-emerald-100 text-emerald-800",
  MISSED: "bg-red-100 text-red-800",
  PENDING: "bg-slate-100 text-slate-700",
  AUTO: "bg-emerald-100 text-emerald-800",
  AUTO_FLAGGED: "bg-amber-100 text-amber-800",
  ACTIVE: "bg-emerald-100 text-emerald-800",
  OFFERED: "bg-sky-100 text-sky-800",
  FUNDED: "bg-emerald-100 text-emerald-800",
  VERIFIED: "bg-emerald-100 text-emerald-800",
  NOT_PARTNER: "bg-red-100 text-red-800",
  NOT_MEMBER: "bg-red-100 text-red-800",
  IDENTITY_MISMATCH: "bg-red-100 text-red-800",
  RIGHTS_CLOSED: "bg-red-100 text-red-800",
  ALREADY_LINKED: "bg-red-100 text-red-800",
};

export function Badge({ status }: { status: string }) {
  return (
    <span className={`inline-block rounded-md px-2 py-0.5 text-xs font-bold tracking-wide ${STATUS_STYLE[status] ?? "bg-slate-100 text-slate-700"}`}>
      {status.replace(/_/g, " ")}
    </span>
  );
}

export function Stat({ label, value, sub, tone = "slate" }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "slate" | "brand" | "amber" | "fuchsia" }) {
  const tones = { slate: "text-slate-900", brand: "text-brand-600", amber: "text-amber-600", fuchsia: "text-fuchsia-700" };
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="text-sm font-medium text-slate-500">{label}</div>
      <div className={`mt-1 whitespace-nowrap text-2xl font-extrabold tabular-nums ${tones[tone]}`}>{value}</div>
      {sub && <div className="mt-1 text-xs text-slate-500">{sub}</div>}
    </div>
  );
}

export function Btn({ children, onClick, disabled, tone = "brand", size = "md", className = "" }: {
  children: ReactNode; onClick?: () => void; disabled?: boolean; tone?: "brand" | "slate" | "red" | "amber" | "ghost"; size?: "md" | "lg"; className?: string;
}) {
  const tones = {
    brand: "bg-brand-600 text-white hover:bg-brand-700",
    slate: "bg-slate-800 text-white hover:bg-slate-900",
    red: "bg-red-600 text-white hover:bg-red-700",
    amber: "bg-amber-500 text-white hover:bg-amber-600",
    ghost: "bg-white text-slate-800 border border-slate-300 hover:bg-slate-50",
  };
  const sizes = { md: "px-4 py-2 text-sm", lg: "px-6 py-3 text-base" };
  return (
    <button onClick={onClick} disabled={disabled}
      className={`rounded-xl font-semibold shadow-sm transition disabled:cursor-not-allowed disabled:opacity-50 ${tones[tone]} ${sizes[size]} ${className}`}>
      {children}
    </button>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{String((error as Error).message ?? error)}</div>;
}

export function ScoreBar({ p }: { p: number }) {
  const color = p >= 0.9 ? "bg-emerald-500" : p >= 0.75 ? "bg-lime-500" : p >= 0.6 ? "bg-amber-500" : "bg-red-500";
  return (
    <div className="flex items-center gap-2">
      <div className="h-2 w-20 overflow-hidden rounded-full bg-slate-200"><div className={`h-full ${color}`} style={{ width: `${Math.round(p * 100)}%` }} /></div>
      <span className="tabular-nums text-sm font-semibold">{p.toFixed(2)}</span>
    </div>
  );
}
