"use client";

import { useState } from "react";

import { Card, cx, ErrorNote, fieldBase, Loading } from "@/components/ui";
import { useApi } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";

type Analytics = {
  days: number;
  tickets: number;
  volume_by_day: { date: string; count: number }[];
  by_category: Record<string, number>;
  by_channel: Record<string, number>;
  by_status: Record<string, number>;
  auto_resolve_rate: number | null;
  auto_resolved: number;
  escalation_rate: number | null;
  escalated: number;
  first_response_minutes: { median: number | null; average: number | null; answered: number };
  sla_first_response_met_rate: number | null;
  edit_rate: number | null;
  drafts_sent_by_agents: number;
  llm: { steps: Record<string, { calls: number; tokens: number; cost_usd: number; avg_latency_ms: number }>; total_cost_usd: number; cost_per_ticket_usd: number | null };
  csat: { score: number | null; responses: number };
};

const L = {
  ar: {
    tickets: "عدد التذاكر", autoResolve: "نسبة الحل التلقائي", escalation: "نسبة التصعيد",
    frt: "متوسط زمن أول رد (الوسيط)", sla: "الالتزام بزمن أول رد", edit: "نسبة تعديل مسودات الذكاء الاصطناعي",
    csat: "رضا العملاء (CSAT)", notCollected: "لا يُجمع بعد", volume: "حجم التذاكر يوميًا",
    byCategory: "حسب التصنيف", byChannel: "حسب القناة", llm: "استهلاك نماذج الذكاء الاصطناعي",
    step: "الخطوة", calls: "الاستدعاءات", tokens: "التوكنز", cost: "التكلفة", latency: "متوسط الزمن",
    total: "الإجمالي", perTicket: "لكل تذكرة", period: "الفترة", daysN: (n: number) => `آخر ${n} يوم`,
    of: (a: number, b: string) => `${a} ${b}`, min: "د", answered: "تم الرد", sent: "مسودة أرسلها موظف",
    escalatedN: "مُصعّدة", autoN: "حُلّت تلقائيًا",
  },
  en: {
    tickets: "Tickets", autoResolve: "Auto-resolve rate", escalation: "Escalation rate",
    frt: "Time to first response (median)", sla: "First-response SLA met", edit: "AI draft edit rate",
    csat: "CSAT", notCollected: "not collected yet", volume: "Tickets per day",
    byCategory: "By category", byChannel: "By channel", llm: "AI model usage",
    step: "Step", calls: "Calls", tokens: "Tokens", cost: "Cost", latency: "Avg latency",
    total: "Total", perTicket: "per ticket", period: "Period", daysN: (n: number) => `Last ${n} days`,
    of: (a: number, b: string) => `${a} ${b}`, min: "min", answered: "answered", sent: "drafts sent by agents",
    escalatedN: "escalated", autoN: "auto-resolved",
  },
};

const pct = (v: number | null) => (v == null ? "—" : `${Math.round(v * 100)}%`);

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-slate-400">{sub}</div>}
    </div>
  );
}

/** Horizontal bars, one hue (magnitude), value labelled on every bar. */
function Bars({ data, label }: { data: [string, number][]; label: (k: string) => string }) {
  const max = Math.max(1, ...data.map(([, v]) => v));
  if (data.length === 0) return <p className="text-sm text-slate-400">—</p>;
  return (
    <ul className="space-y-2">
      {data.map(([k, v]) => (
        <li key={k} className="group grid grid-cols-[7rem_1fr_2.5rem] items-center gap-2 text-sm" title={`${label(k)}: ${v}`}>
          <span className="truncate text-slate-600">{label(k)}</span>
          <div className="h-3 rounded-e bg-slate-100">
            <div className="h-full rounded-e bg-sky-600 transition-opacity group-hover:opacity-80" style={{ width: `${(v / max) * 100}%` }} />
          </div>
          <span className="text-end tabular-nums text-slate-700">{v}</span>
        </li>
      ))}
    </ul>
  );
}

/** Vertical bars per day with hover tooltip. Always LTR: time runs left to right. */
function DayBars({ data, fmt }: { data: { date: string; count: number }[]; fmt: (d: string) => string }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...data.map((d) => d.count));
  if (data.length === 0) return <p className="text-sm text-slate-400">—</p>;
  return (
    <div dir="ltr" className="relative">
      <div className="flex h-40 items-end gap-0.5 border-b border-slate-200">
        {data.map((d, i) => (
          <div key={d.date} className="flex h-full flex-1 items-end" onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <div className={cx("w-full rounded-t bg-sky-600", hover === i && "bg-sky-800")} style={{ height: `${(d.count / max) * 100}%`, minHeight: d.count ? 2 : 0 }} />
          </div>
        ))}
      </div>
      <div className="mt-1 flex justify-between text-xs text-slate-400">
        <span>{fmt(data[0].date)}</span>
        <span>{fmt(data[data.length - 1].date)}</span>
      </div>
      {hover != null && (
        <div className="pointer-events-none absolute top-0 whitespace-nowrap rounded bg-slate-900 px-2 py-1 text-xs text-white"
          style={hover > data.length / 2 ? { right: `${((data.length - hover - 1) / data.length) * 100}%` } : { left: `${(hover / data.length) * 100}%` }}>
          {fmt(data[hover].date)}: <b>{data[hover].count}</b>
        </div>
      )}
    </div>
  );
}

export default function AnalyticsPage() {
  const { t, e, locale } = useI18n();
  const l = L[locale];
  const [days, setDays] = useState("30");
  const { data: a, error } = useApi<Analytics>("/analytics", { days });
  const fmtDay = (d: string) => new Intl.DateTimeFormat(locale === "ar" ? "ar-EG" : "en-GB", { day: "numeric", month: "short" }).format(new Date(d));
  const sorted = (o: Record<string, number>) => Object.entries(o).sort((x, y) => y[1] - x[1]);

  return (
    <div className="space-y-4 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">{t.analytics}</h1>
        <select aria-label={l.period} className={cx(fieldBase, "w-auto")} value={days} onChange={(ev) => setDays(ev.target.value)}>
          {["7", "30", "90"].map((d) => <option key={d} value={d}>{l.daysN(Number(d))}</option>)}
        </select>
      </div>
      <ErrorNote message={error} />
      {!a ? <Loading /> : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Tile label={l.tickets} value={String(a.tickets)} />
            <Tile label={l.autoResolve} value={pct(a.auto_resolve_rate)} sub={l.of(a.auto_resolved, l.autoN)} />
            <Tile label={l.escalation} value={pct(a.escalation_rate)} sub={l.of(a.escalated, l.escalatedN)} />
            <Tile label={l.frt} value={a.first_response_minutes.median == null ? "—" : `${a.first_response_minutes.median} ${l.min}`} sub={l.of(a.first_response_minutes.answered, l.answered)} />
            <Tile label={l.sla} value={pct(a.sla_first_response_met_rate)} />
            <Tile label={l.edit} value={pct(a.edit_rate)} sub={l.of(a.drafts_sent_by_agents, l.sent)} />
            <Tile label={`${l.cost} (${l.perTicket})`} value={a.llm.cost_per_ticket_usd == null ? "—" : `$${a.llm.cost_per_ticket_usd.toFixed(4)}`} sub={`${l.total} $${a.llm.total_cost_usd.toFixed(4)}`} />
            <Tile label={l.csat} value="—" sub={l.notCollected} />
          </div>

          <Card title={l.volume}><DayBars data={a.volume_by_day} fmt={fmtDay} /></Card>

          <div className="grid gap-4 md:grid-cols-2">
            <Card title={l.byCategory}><Bars data={sorted(a.by_category)} label={e} /></Card>
            <Card title={l.byChannel}><Bars data={sorted(a.by_channel)} label={e} /></Card>
          </div>

          <Card title={l.llm}>
            <table className="w-full text-sm">
              <thead className="text-xs text-slate-500">
                <tr>{[l.step, l.calls, l.tokens, l.cost, l.latency].map((h) => <th key={h} className="px-2 py-1.5 text-start font-medium">{h}</th>)}</tr>
              </thead>
              <tbody className="divide-y divide-slate-100 tabular-nums">
                {Object.entries(a.llm.steps).map(([k, s]) => (
                  <tr key={k}>
                    <td className="px-2 py-1.5">{k}</td>
                    <td className="px-2 py-1.5">{s.calls}</td>
                    <td className="px-2 py-1.5">{s.tokens.toLocaleString()}</td>
                    <td className="px-2 py-1.5">${s.cost_usd.toFixed(4)}</td>
                    <td className="px-2 py-1.5">{s.avg_latency_ms} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </>
      )}
    </div>
  );
}
