"use client";

import Link from "next/link";
import { use, useEffect, useState } from "react";

import { Auto, Badge, Button, Card, ConfidenceBar, cx, EnumBadge, ErrorNote, Field, fieldBase, inputCls, Loading } from "@/components/ui";
import { api, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import type { Action, Message, TicketDetail, User } from "@/lib/types";

export default function TicketPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { t, e, fmtDate } = useI18n();
  const { user } = useAuth();
  const { data: tk, error, setData, reload } = useApi<TicketDetail>(`/tickets/${id}`, undefined, 10000);
  const canListUsers = user?.role !== "agent";
  const { data: users } = useApi<User[]>(canListUsers ? "/users" : null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  async function act(fn: () => Promise<TicketDetail | unknown>, message?: string) {
    setBusy(true);
    setActionError(null);
    try {
      const res = await fn();
      if (res && typeof res === "object" && "messages" in res) setData(res as TicketDetail);
      else await reload();
      setNotice(message ?? null);
    } catch (err) {
      setActionError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (error && !tk) return <div className="p-6"><ErrorNote message={error} /></div>;
  if (!tk) return <Loading />;

  const userName = (uid: string | null) => users?.find((u) => u.id === uid)?.full_name ?? (uid === user?.id ? user?.full_name : null);
  const done = tk.status === "resolved" || tk.status === "closed";

  return (
    <div className="space-y-4 p-6">
      {/* header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <Link href="/inbox" className="text-xs text-sky-700 hover:underline">← {t.inbox}</Link>
          <h1 className="text-xl font-semibold" dir="auto">{tk.subject || "—"}</h1>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <EnumBadge kind="status" value={tk.status} />
            <EnumBadge kind="priority" value={tk.priority} />
            <Badge>{e(tk.category)}</Badge>
            <Badge>{e(tk.channel_type)}</Badge>
            <span className="text-slate-500">{t.sla}:</span> <EnumBadge kind="sla" value={tk.sla_state} />
            {tk.team && <span className="text-slate-500">{t.team}: {tk.team}</span>}
            <span className="text-slate-500">
              {t.assignee}: {userName(tk.assignee_id) ?? t.unassigned}
            </span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {tk.assignee_id !== user?.id && (
            <Button disabled={busy} onClick={() => act(() => post(`/tickets/${id}/assign`, { user_id: user?.id }))}>{t.assignMe}</Button>
          )}
          {canListUsers && users && (
            <select aria-label={t.assignTo} className={cx(fieldBase, "w-auto")} value={tk.assignee_id ?? ""} disabled={busy}
              onChange={(ev) => act(() => post(`/tickets/${id}/assign`, { user_id: ev.target.value || null }))}>
              <option value="">{t.assignTo}: {t.unassigned}</option>
              {users.filter((u) => u.is_active).map((u) => <option key={u.id} value={u.id}>{u.full_name} ({e(u.role)})</option>)}
            </select>
          )}
          {!done && <EscalateButton busy={busy} onEscalate={(reason) => act(() => post(`/tickets/${id}/escalate`, { reason }))} />}
          {!done ? (
            <>
              <Button disabled={busy} onClick={() => act(() => post(`/tickets/${id}/status`, { status: "resolved" }))}>{t.resolve}</Button>
              <Button disabled={busy} onClick={() => act(() => post(`/tickets/${id}/status`, { status: "closed" }))}>{t.close}</Button>
            </>
          ) : (
            <Button disabled={busy} onClick={() => act(() => post(`/tickets/${id}/status`, { status: "open" }))}>{t.reopen}</Button>
          )}
        </div>
      </div>

      <ErrorNote message={actionError} />
      {notice && <p className="rounded-md bg-sky-50 px-3 py-2 text-sm text-sky-800">{notice}</p>}

      <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
        <div className="min-w-0 space-y-4">
          <Card title={t.conversation}>
            <div className="space-y-3">
              {tk.messages.map((m) => <Bubble key={m.id} m={m} name={userName(m.author_user_id)} />)}
            </div>
          </Card>

          <Composer tk={tk} busy={busy} act={act} />
        </div>

        <div className="space-y-4">
          <CustomerCard tk={tk} />
          {tk.escalations.length > 0 && (
            <Card title={t.escalations}>
              <ul className="space-y-2 text-sm">
                {tk.escalations.map((x) => (
                  <li key={x.id} className={cx("rounded-md p-2 ring-1", x.resolved_at ? "bg-slate-50 ring-slate-200" : "bg-rose-50 ring-rose-200")}>
                    <div className="font-medium">{e(x.reason_code)}</div>
                    {x.reason_detail && <div className="ltr text-xs text-slate-500">{x.reason_detail}</div>}
                    {x.summary && <Auto className="mt-1 text-xs text-slate-700">{x.summary}</Auto>}
                    <div className="mt-1 text-xs text-slate-400">{x.team} · {fmtDate(x.created_at)}</div>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <ActionsCard tk={tk} busy={busy} act={act} />
          <AnalysisCard tk={tk} />
        </div>
      </div>
    </div>
  );
}

function Bubble({ m, name }: { m: Message; name: string | null | undefined }) {
  const { t, fmtDate } = useI18n();
  const who = { customer: t.fromCustomer, ai: t.fromAI, user: name ?? t.fromAgent, system: t.fromSystem }[m.author_type];
  const style =
    m.direction === "inbound"
      ? "bg-slate-100 me-12"
      : m.direction === "internal_note"
        ? "bg-amber-50 ring-1 ring-amber-200 ms-12"
        : "bg-sky-50 ring-1 ring-sky-100 ms-12";
  return (
    <div className={cx("rounded-lg px-3 py-2", style)}>
      <div className="mb-1 flex items-center justify-between gap-2 text-xs text-slate-500">
        <span className="font-medium">
          {who}
          {m.direction === "internal_note" && <> · {t.internalNote}</>}
        </span>
        <span>{fmtDate(m.created_at)}</span>
      </div>
      <Auto className="text-sm">{m.body}</Auto>
    </div>
  );
}

function EscalateButton({ busy, onEscalate }: { busy: boolean; onEscalate: (reason: string) => void }) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  if (!open) return <Button variant="danger" disabled={busy} onClick={() => setOpen(true)}>{t.escalate}</Button>;
  return (
    <form className="flex gap-2" onSubmit={(ev) => { ev.preventDefault(); if (reason.trim().length > 1) { onEscalate(reason.trim()); setOpen(false); setReason(""); } }}>
      <input autoFocus className={cx(fieldBase, "w-56")} placeholder={t.escalateReason} value={reason} onChange={(ev) => setReason(ev.target.value)} />
      <Button variant="danger" disabled={busy || reason.trim().length < 2}>{t.escalate}</Button>
      <Button type="button" variant="ghost" onClick={() => setOpen(false)}>{t.cancel}</Button>
    </form>
  );
}

type Act = (fn: () => Promise<unknown>, message?: string) => Promise<void>;

function Composer({ tk, busy, act }: { tk: TicketDetail; busy: boolean; act: Act }) {
  const { t } = useI18n();
  const draft = tk.suggested_reply;
  const [text, setText] = useState(draft?.body ?? "");
  const [note, setNote] = useState("");
  const [mode, setMode] = useState<"reply" | "note">("reply");

  // A new draft (after regenerate) replaces the text; polling the same draft does not.
  useEffect(() => setText(draft?.body ?? ""), [draft?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const edited = draft ? text.trim() !== draft.body.trim() : false;
  const closed = tk.status === "closed";

  return (
    <Card
      title={
        <div className="flex gap-3">
          {(["reply", "note"] as const).map((m) => (
            <button key={m} onClick={() => setMode(m)} className={cx("text-sm", mode === m ? "font-semibold text-sky-700" : "font-normal text-slate-500")}>
              {m === "reply" ? (draft ? t.aiDraft : t.send) : t.addNote}
            </button>
          ))}
        </div>
      }
      actions={
        mode === "reply" && (
          <Button variant="ghost" disabled={busy || closed} onClick={() => act(() => post(`/tickets/${tk.id}/regenerate`), t.regenerating)}>
            ↻ {t.regenerate}
          </Button>
        )
      }
    >
      {mode === "reply" ? (
        <div className="space-y-3">
          {draft ? (
            <div className="flex flex-wrap items-center gap-4 text-xs text-slate-500">
              <span className="flex items-center gap-2">{t.confidence}: <ConfidenceBar value={draft.confidence} /></span>
              {draft.citations.length > 0 && (
                <span className="flex flex-wrap items-center gap-1">
                  {t.sources}:
                  {draft.citations.map((c, i) => (
                    <Badge key={i} tone={c.tool ? "purple" : "blue"} title={c.similarity ? `${Math.round(c.similarity * 100)}%` : undefined}>
                      {c.tool ? `⚙ ${c.title}` : c.title}
                    </Badge>
                  ))}
                </span>
              )}
            </div>
          ) : (
            <p className="text-sm text-slate-500">{t.noDraft}</p>
          )}
          <textarea dir="auto" rows={8} className={inputCls} placeholder={t.replyPlaceholder} value={text} onChange={(ev) => setText(ev.target.value)} disabled={closed} />
          <div className="flex flex-wrap gap-2">
            <Button
              variant="primary"
              disabled={busy || closed || !text.trim()}
              onClick={() => act(() => post(`/tickets/${tk.id}/reply`, { body: text, suggested_reply_id: draft?.id ?? null }))}
            >
              {draft ? (edited ? t.sendEdited : t.sendAsIs) : t.send}
            </Button>
            {edited && <Button variant="ghost" onClick={() => setText(draft!.body)}>{t.cancel}</Button>}
          </div>
        </div>
      ) : (
        <div className="space-y-3">
          <textarea dir="auto" rows={4} className={cx(inputCls, "bg-amber-50")} placeholder={t.notePlaceholder} value={note} onChange={(ev) => setNote(ev.target.value)} />
          <Button disabled={busy || !note.trim()} onClick={() => act(async () => { const r = await post(`/tickets/${tk.id}/notes`, { body: note }); setNote(""); return r; })}>
            {t.addNote}
          </Button>
        </div>
      )}
    </Card>
  );
}

function CustomerCard({ tk }: { tk: TicketDetail }) {
  const { t, e } = useI18n();
  const c = tk.customer;
  return (
    <Card title={t.customerPanel}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-sm">
        <dt className="text-slate-500">{t.customer}</dt><dd dir="auto">{c.name}</dd>
        <dt className="text-slate-500">ID</dt><dd className="ltr text-start">{c.external_id}</dd>
        <dt className="text-slate-500">{t.tier}</dt><dd><Badge tone={c.tier === "standard" ? "gray" : "purple"}>{e(c.tier)}</Badge></dd>
        {c.email && (<><dt className="text-slate-500">{t.email}</dt><dd className="ltr truncate text-start">{c.email}</dd></>)}
        {c.phone && (<><dt className="text-slate-500">{t.phone}</dt><dd className="ltr text-start">{c.phone}</dd></>)}
      </dl>
    </Card>
  );
}

function AnalysisCard({ tk }: { tk: TicketDetail }) {
  const { t, e } = useI18n();
  const c = tk.classification;
  if (!c) return null;
  return (
    <Card title={t.analysis}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 text-sm">
        <dt className="text-slate-500">{t.category}</dt><dd>{e(c.category)}</dd>
        <dt className="text-slate-500">{t.sentiment}</dt><dd>{e(c.sentiment)}</dd>
        <dt className="text-slate-500">{t.intent}</dt><dd dir="auto">{c.intent}</dd>
        <dt className="text-slate-500">{t.confidence}</dt><dd><ConfidenceBar value={c.confidence} /></dd>
        {tk.priority_reason && (<><dt className="text-slate-500">{t.why}</dt><dd className="ltr text-start text-xs">{tk.priority_reason}</dd></>)}
        {c.sensitivity_reasons.length > 0 && (
          <><dt className="text-slate-500">{t.escalations}</dt>
            <dd className="flex flex-wrap gap-1">{c.sensitivity_reasons.map((r) => <Badge key={r} tone="red" title={r}>{e(r.split(":")[0])}</Badge>)}</dd></>
        )}
      </dl>
      <div className="ltr mt-3 border-t border-slate-100 pt-2 text-end text-xs text-slate-400">
        {c.model} · {tk.usage.llm_calls} calls · {tk.usage.tokens} tok · ${tk.usage.cost_usd.toFixed(5)} · {tk.usage.llm_latency_ms} ms
      </div>
    </Card>
  );
}

function ActionRow({ a, busy, act }: { a: Action; busy: boolean; act: Act }) {
  const { t, e } = useI18n();
  const [reason, setReason] = useState("");
  return (
    <li className="space-y-1.5 rounded-md p-2 ring-1 ring-slate-200">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium">{e(a.tool)}</span>
        <EnumBadge kind="action" value={a.status} />
      </div>
      <pre className="ltr overflow-x-auto rounded bg-slate-50 p-1.5 text-xs text-slate-600">{JSON.stringify(a.inputs)}</pre>
      {a.policy_reason && <div className="ltr text-start text-xs text-slate-500">{t.policy}: {a.policy_reason}</div>}
      {a.outputs && <pre className="ltr overflow-x-auto rounded bg-emerald-50 p-1.5 text-xs text-emerald-800">{JSON.stringify(a.outputs, null, 1)}</pre>}
      {a.error && <div className="text-xs text-rose-600">{a.error}</div>}
      {a.status === "pending_approval" && (
        <div className="flex flex-wrap gap-2 pt-1">
          <Button variant="primary" disabled={busy} onClick={() => act(() => post(`/actions/${a.id}/approve`))}>{t.approve}</Button>
          <input className={cx(fieldBase, "w-32 flex-1")} placeholder={t.why} value={reason} onChange={(ev) => setReason(ev.target.value)} />
          <Button disabled={busy} onClick={() => act(() => post(`/actions/${a.id}/reject`, { reason: reason || null }))}>{t.reject}</Button>
        </div>
      )}
    </li>
  );
}

function ActionsCard({ tk, busy, act }: { tk: TicketDetail; busy: boolean; act: Act }) {
  const { t, e } = useI18n();
  const { data: tools } = useApi<{ name: string; args_schema: { properties?: Record<string, unknown> } }[]>("/tools");
  const [tool, setTool] = useState("");
  const [args, setArgs] = useState("{}");
  const [argError, setArgError] = useState<string | null>(null);

  function pick(name: string) {
    setTool(name);
    const props = tools?.find((x) => x.name === name)?.args_schema.properties ?? {};
    const template: Record<string, unknown> = {};
    for (const k of Object.keys(props)) {
      template[k] = k === "customer_id" ? tk.customer.external_id : k === "amount" ? 0 : k === "customer_confirmed" ? false : k === "ticket_id" ? tk.id : "";
    }
    setArgs(JSON.stringify(template, null, 1));
  }

  function runTool() {
    let parsed: unknown;
    try {
      parsed = JSON.parse(args);
    } catch {
      setArgError("JSON");
      return;
    }
    setArgError(null);
    act(() => api(`/tickets/${tk.id}/actions`, { method: "POST", body: JSON.stringify({ tool, args: parsed }) }));
  }

  return (
    <Card title={t.actions}>
      {tk.actions.length > 0 ? (
        <ul className="mb-3 space-y-2">
          {[...tk.actions].reverse().map((a) => <ActionRow key={a.id} a={a} busy={busy} act={act} />)}
        </ul>
      ) : (
        <p className="mb-3 text-sm text-slate-400">{t.empty}</p>
      )}
      <details className="text-sm">
        <summary className="cursor-pointer text-sky-700">{t.runTool}</summary>
        <div className="mt-2 space-y-2">
          <select className={inputCls} value={tool} onChange={(ev) => pick(ev.target.value)}>
            <option value="">—</option>
            {tools?.map((x) => <option key={x.name} value={x.name}>{e(x.name)}</option>)}
          </select>
          {tool && (
            <>
              <Field label={t.arguments}>
                <textarea dir="ltr" rows={4} className={cx(inputCls, "font-mono text-xs")} value={args} onChange={(ev) => setArgs(ev.target.value)} />
              </Field>
              <ErrorNote message={argError && `${t.error}: ${argError}`} />
              <Button variant="primary" disabled={busy} onClick={runTool}>{t.run}</Button>
            </>
          )}
        </div>
      </details>
    </Card>
  );
}
