"use client";

import Link from "next/link";
import { useState } from "react";

import { Badge, Button, cx, EnumBadge, ErrorNote, fieldBase, inputCls, Loading } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import type { TicketSummary } from "@/lib/types";

const STATUSES = ["new", "open", "escalated", "pending_approval", "pending_customer", "resolved", "closed"];
const PRIORITIES = ["urgent", "high", "medium", "low"];
const CATEGORIES = ["billing", "technical", "shipping", "account_access", "refund", "complaint", "general"];
const CHANNELS = ["email", "webchat", "api"];

function useRelative() {
  const { t, locale } = useI18n();
  return (iso: string | null) => {
    if (!iso) return "";
    const mins = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
    const abs = Math.abs(mins);
    const n = abs < 60 ? `${abs}${locale === "ar" ? "د" : "m"}` : abs < 1440 ? `${Math.round(abs / 60)}${locale === "ar" ? "س" : "h"}` : `${Math.round(abs / 1440)}${locale === "ar" ? "ي" : "d"}`;
    return mins >= 0 ? `${t.dueIn} ${n}` : `${t.overdue} ${n}`;
  };
}

function Select({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: { value: string; label: string }[] }) {
  const { t } = useI18n();
  return (
    <select aria-label={label} className={cx(fieldBase, "w-auto")} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{label}: {t.all}</option>
      {options.map((o) => (
        <option key={o.value} value={o.value}>{o.label}</option>
      ))}
    </select>
  );
}

export default function InboxPage() {
  const { t, e, fmtDate } = useI18n();
  const rel = useRelative();
  const [f, setF] = useState({ status: "", priority: "", category: "", channel: "", assignee: "", sla: "", q: "" });
  const [q, setQ] = useState("");
  const set = (k: keyof typeof f) => (v: string) => setF((s) => ({ ...s, [k]: v }));

  const { data, error, loading, reload } = useApi<TicketSummary[]>("/tickets", { ...f, limit: "100" }, 15000);
  const { data: counts } = useApi<Record<string, number>>("/tickets/counts", undefined, 15000);
  const opts = (vals: string[]) => vals.map((v) => ({ value: v, label: e(v) }));

  return (
    <div className="space-y-4 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">{t.inbox}</h1>
        <div className="flex flex-wrap gap-2 text-xs">
          {["new", "open", "escalated", "pending_approval", "pending_customer"].map((s) => (
            <button key={s} onClick={() => set("status")(f.status === s ? "" : s)} className={cx("rounded-full px-2.5 py-1 ring-1", f.status === s ? "bg-sky-600 text-white ring-sky-600" : "bg-white text-slate-600 ring-slate-200 hover:bg-slate-50")}>
              {e(s)} <span className="tabular-nums opacity-75">{counts?.[s] ?? 0}</span>
            </button>
          ))}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <form onSubmit={(ev) => { ev.preventDefault(); set("q")(q); }} className="flex gap-2">
          <input className={cx(fieldBase, "w-56")} placeholder={`${t.search}: ${t.customer}, ${t.subject}`} value={q} onChange={(ev) => setQ(ev.target.value)} />
        </form>
        <Select label={t.status} value={f.status} onChange={set("status")} options={opts(STATUSES)} />
        <Select label={t.priority} value={f.priority} onChange={set("priority")} options={opts(PRIORITIES)} />
        <Select label={t.category} value={f.category} onChange={set("category")} options={opts(CATEGORIES)} />
        <Select label={t.channel} value={f.channel} onChange={set("channel")} options={opts(CHANNELS)} />
        <Select label={t.assignee} value={f.assignee} onChange={set("assignee")} options={[{ value: "me", label: t.mine }, { value: "none", label: t.unassigned }]} />
        <Select label={t.sla} value={f.sla} onChange={set("sla")} options={[{ value: "at_risk", label: t.atRisk }, { value: "breached", label: t.breached }]} />
        <Button variant="ghost" onClick={reload}>{t.refresh}</Button>
      </div>

      <ErrorNote message={error} />
      {loading && !data ? (
        <Loading />
      ) : (
        <div className="overflow-x-auto rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500">
              <tr className="text-start">
                {[t.priority, t.subject, t.customer, t.category, t.status, t.sla, t.team, t.created].map((h) => (
                  <th key={h} className="px-3 py-2 text-start font-medium">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data?.length === 0 && (
                <tr><td colSpan={8} className="px-3 py-8 text-center text-slate-400">{t.empty}</td></tr>
              )}
              {data?.map((tk) => (
                <tr key={tk.id} className="hover:bg-slate-50">
                  <td className="px-3 py-2"><EnumBadge kind="priority" value={tk.priority} /></td>
                  <td className="max-w-xs px-3 py-2">
                    <Link href={`/tickets/${tk.id}`} className="block truncate font-medium text-slate-800 hover:text-sky-700" dir="auto">
                      {tk.subject || "—"}
                    </Link>
                    <span className="text-xs text-slate-400">{e(tk.channel_type)}</span>
                  </td>
                  <td className="px-3 py-2">
                    <span dir="auto">{tk.customer_name}</span>{" "}
                    {tk.customer_tier !== "standard" && <Badge tone="purple">{e(tk.customer_tier)}</Badge>}
                  </td>
                  <td className="px-3 py-2">{e(tk.category)}</td>
                  <td className="px-3 py-2"><EnumBadge kind="status" value={tk.status} /></td>
                  <td className="px-3 py-2">
                    <EnumBadge kind="sla" value={tk.sla_state} />
                    {(tk.sla_state === "ok" || tk.sla_state === "at_risk" || tk.sla_state === "breached") && (
                      <div className="text-xs text-slate-400">{rel(tk.sla_first_response_due_at)}</div>
                    )}
                  </td>
                  <td className="px-3 py-2 text-slate-600">{tk.team ?? "—"}</td>
                  <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-500">{fmtDate(tk.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
