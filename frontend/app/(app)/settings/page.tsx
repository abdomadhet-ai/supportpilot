"use client";

import { useEffect, useState } from "react";

import { ChannelsSettings } from "@/components/ChannelsSettings";
import { TeamSettings } from "@/components/TeamSettings";
import { Badge, Button, Card, cx, ErrorNote, Field, fieldBase, inputCls, Loading } from "@/components/ui";
import { put } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import type { ActionPolicy, SLAPolicy, TenantSettings } from "@/lib/types";

const CATEGORIES = ["billing", "technical", "shipping", "account_access", "refund", "complaint", "general"];
const TIERS = ["standard", "premium", "vip"];
const PRIORITIES = ["urgent", "high", "medium", "low"];

const TABS = ["general", "team", "channels", "policies", "sla"] as const;
type Tab = (typeof TABS)[number];

export default function SettingsPage() {
  const { t } = useI18n();
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [tab, setTabState] = useState<Tab>("general");
  useEffect(() => {
    const q = new URLSearchParams(window.location.search).get("tab");
    if (q && (TABS as readonly string[]).includes(q)) setTabState(q as Tab);
  }, []);
  const setTab = (k: Tab) => {
    setTabState(k);
    window.history.replaceState(null, "", `?tab=${k}`);
  };
  return (
    <div className="space-y-4 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">{t.settings}</h1>
        <div className="flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1 text-sm">
          {([["general", t.general], ["team", t.team_], ["channels", t.channels], ["policies", t.actionPolicies], ["sla", t.slaPolicies]] as const).map(([k, l]) => (
            <button key={k} onClick={() => setTab(k)} className={cx("rounded-md px-3 py-1", tab === k ? "bg-white font-medium shadow-sm" : "text-slate-600")}>{l}</button>
          ))}
        </div>
      </div>
      {!isAdmin && <p className="rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800">{t.adminOnly}</p>}
      {tab === "general" && <General readOnly={!isAdmin} />}
      {tab === "team" && <TeamSettings readOnly={!isAdmin} />}
      {tab === "channels" && <ChannelsSettings readOnly={!isAdmin} />}
      {tab === "policies" && <Policies readOnly={!isAdmin} />}
      {tab === "sla" && <Sla readOnly={!isAdmin} />}
    </div>
  );
}

function useSaver() {
  const { t } = useI18n();
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  async function save(fn: () => Promise<unknown>) {
    setMsg(null);
    setErr(null);
    try {
      await fn();
      setMsg(t.saved);
    } catch (ex) {
      setErr((ex as Error).message);
    }
  }
  const status = (
    <>
      <ErrorNote message={err} />
      {msg && <span className="text-sm text-emerald-700">{msg}</span>}
    </>
  );
  return { save, status };
}

function General({ readOnly }: { readOnly: boolean }) {
  const { t, e } = useI18n();
  const { data, error } = useApi<TenantSettings>("/settings");
  const [s, setS] = useState<TenantSettings | null>(null);
  const { save, status } = useSaver();
  useEffect(() => { if (data) setS(data); }, [data]);
  if (error) return <ErrorNote message={error} />;
  if (!s) return <Loading />;

  const num = (k: keyof TenantSettings, step = 1) => (
    <input type="number" step={step} dir="ltr" className={inputCls} disabled={readOnly} value={s[k] as number}
      onChange={(ev) => setS({ ...s, [k]: Number(ev.target.value) })} />
  );
  const toggle = (k: "auto_send_categories" | "negative_sentiment_escalation_tiers", v: string) => {
    const list = s[k] as string[];
    setS({ ...s, [k]: list.includes(v) ? list.filter((x) => x !== v) : [...list, v] });
  };

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title={t.autoSend}>
        <div className="space-y-3">
          <Field label={t.autoSendMin} hint="0 – 1">{num("auto_send_min_confidence", 0.01)}</Field>
          <Field label={t.autoSendCategories}>
            <div className="flex flex-wrap gap-2">
              {CATEGORIES.map((c) => (
                <label key={c} className="flex items-center gap-1 text-sm">
                  <input type="checkbox" disabled={readOnly} checked={s.auto_send_categories.includes(c as never)} onChange={() => toggle("auto_send_categories", c)} />
                  {e(c)}
                </label>
              ))}
            </div>
          </Field>
          <Field label={t.kbMinRelevance} hint="0 – 1">{num("kb_min_relevance", 0.01)}</Field>
        </div>
      </Card>
      <Card title={t.escalations}>
        <div className="space-y-3">
          <Field label={`${t.refundEscalation} (${s.default_currency})`}>{num("refund_escalation_amount")}</Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label={t.repeatContact}>{num("repeat_contact_threshold")}</Field>
            <Field label={t.repeatWindow}>{num("repeat_contact_window_days")}</Field>
          </div>
          <Field label={t.escalationMinConfidence} hint="0 – 1">{num("escalation_min_confidence", 0.01)}</Field>
          <Field label={t.negativeTiers}>
            <div className="flex gap-3">
              {TIERS.map((c) => (
                <label key={c} className="flex items-center gap-1 text-sm">
                  <input type="checkbox" disabled={readOnly} checked={s.negative_sentiment_escalation_tiers.includes(c)} onChange={() => toggle("negative_sentiment_escalation_tiers", c)} />
                  {e(c)}
                </label>
              ))}
            </div>
          </Field>
          <Field label={t.escalationTeam}>
            <input dir="ltr" className={inputCls} disabled={readOnly} value={s.escalation_team} onChange={(ev) => setS({ ...s, escalation_team: ev.target.value })} />
          </Field>
        </div>
      </Card>
      <Card title={t.categoryTeams}>
        <div className="grid grid-cols-2 gap-2">
          {CATEGORIES.map((c) => (
            <Field key={c} label={e(c)}>
              <input dir="ltr" className={inputCls} disabled={readOnly} value={s.category_teams[c] ?? ""}
                onChange={(ev) => setS({ ...s, category_teams: { ...s.category_teams, [c]: ev.target.value } })} />
            </Field>
          ))}
        </div>
      </Card>
      {!readOnly && (
        <div className="flex items-center gap-3 lg:col-span-2">
          <Button variant="primary" onClick={() => save(() => put("/settings", s))}>{t.save}</Button>
          {status}
        </div>
      )}
    </div>
  );
}

function PolicyRow({ p, readOnly, onSave }: { p: ActionPolicy; readOnly: boolean; onSave: (mode: string, limits: unknown) => void }) {
  const { t, e } = useI18n();
  const [mode, setMode] = useState(p.mode);
  const [limits, setLimits] = useState(JSON.stringify(p.limits));
  const [bad, setBad] = useState(false);
  return (
    <tr>
      <td className="px-3 py-2 font-medium">{e(p.tool)}<div className="ltr text-start text-xs text-slate-400">{p.tool}</div></td>
      <td className="px-3 py-2">
        {readOnly ? <Badge>{e(p.mode)}</Badge> : (
          <select className={cx(fieldBase, "w-auto")} value={mode} onChange={(ev) => setMode(ev.target.value as ActionPolicy["mode"])}>
            {["auto", "approval", "forbidden"].map((m) => <option key={m} value={m}>{e(m)}</option>)}
          </select>
        )}
      </td>
      <td className="px-3 py-2">
        <input dir="ltr" className={cx(inputCls, "font-mono text-xs", bad && "border-rose-400")} disabled={readOnly} value={limits} onChange={(ev) => setLimits(ev.target.value)} />
      </td>
      <td className="px-3 py-2">
        {!readOnly && (
          <Button onClick={() => {
            try { const parsed = JSON.parse(limits || "{}"); setBad(false); onSave(mode, parsed); } catch { setBad(true); }
          }}>{t.save}</Button>
        )}
      </td>
    </tr>
  );
}

function Policies({ readOnly }: { readOnly: boolean }) {
  const { t } = useI18n();
  const { data, error, reload } = useApi<ActionPolicy[]>("/settings/action-policies");
  const { save, status } = useSaver();
  if (error) return <ErrorNote message={error} />;
  if (!data) return <Loading />;
  return (
    <Card title={t.actionPolicies} actions={status}>
      <p className="ltr mb-3 text-start text-xs text-slate-500">
        limits: forbidden_above, max_auto_amount, requires_identity_check, requires_customer_confirmation, approver_roles
      </p>
      <table className="w-full text-sm">
        <thead className="text-xs text-slate-500"><tr>{["", t.mode, t.limits, ""].map((h, i) => <th key={i} className="px-3 py-2 text-start font-medium">{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-slate-100">
          {data.map((p) => (
            <PolicyRow key={p.tool} p={p} readOnly={readOnly}
              onSave={(mode, limits) => save(async () => { await put(`/settings/action-policies/${p.tool}`, { mode, limits }); reload(); })} />
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function Sla({ readOnly }: { readOnly: boolean }) {
  const { t, e } = useI18n();
  const { data, error } = useApi<SLAPolicy[]>("/settings/sla");
  const [grid, setGrid] = useState<Record<string, SLAPolicy>>({});
  const { save, status } = useSaver();
  useEffect(() => {
    if (data) setGrid(Object.fromEntries(data.map((p) => [`${p.customer_tier}:${p.priority}`, p])));
  }, [data]);
  if (error) return <ErrorNote message={error} />;
  if (!data) return <Loading />;

  const cell = (tier: string, pr: string, k: "first_response_minutes" | "resolution_minutes") => {
    const key = `${tier}:${pr}`;
    const row = grid[key] ?? { customer_tier: tier, priority: pr, first_response_minutes: 0, resolution_minutes: 0 };
    return (
      <input type="number" min={1} dir="ltr" className={cx(fieldBase, "w-20")} disabled={readOnly} value={row[k] || ""}
        onChange={(ev) => setGrid({ ...grid, [key]: { ...row, [k]: Number(ev.target.value) } as SLAPolicy })} />
    );
  };

  return (
    <Card title={t.slaPolicies} actions={status}>
      <div className="overflow-x-auto">
        <table className="text-sm">
          <thead className="text-xs text-slate-500">
            <tr>
              <th className="px-2 py-2 text-start font-medium">{t.tier}</th>
              {PRIORITIES.map((p) => <th key={p} colSpan={2} className="px-2 py-2 text-center font-medium">{e(p)}</th>)}
            </tr>
            <tr>
              <th />
              {PRIORITIES.map((p) => [
                <th key={`${p}f`} className="px-2 pb-2 text-xs font-normal">{t.firstResponse}</th>,
                <th key={`${p}r`} className="px-2 pb-2 text-xs font-normal">{t.resolution}</th>,
              ])}
            </tr>
          </thead>
          <tbody>
            {TIERS.map((tier) => (
              <tr key={tier}>
                <td className="px-2 py-1 font-medium">{e(tier)}</td>
                {PRIORITIES.map((pr) => [
                  <td key={`${pr}f`} className="px-2 py-1">{cell(tier, pr, "first_response_minutes")}</td>,
                  <td key={`${pr}r`} className="px-2 py-1">{cell(tier, pr, "resolution_minutes")}</td>,
                ])}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!readOnly && (
        <Button className="mt-3" variant="primary" onClick={() => save(async () => {
          for (const row of Object.values(grid)) {
            if (row.first_response_minutes > 0 && row.resolution_minutes > 0) await put("/settings/sla", row);
          }
        })}>{t.save}</Button>
      )}
    </Card>
  );
}
