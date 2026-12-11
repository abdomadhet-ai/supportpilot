"use client";

import Link from "next/link";
import { useState } from "react";

import { Button, cx, ErrorNote, fieldBase, inputCls, Loading } from "@/components/ui";
import { post } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import type { Action } from "@/lib/types";

export default function ApprovalsPage() {
  const { t, e, fmtDate } = useI18n();
  const { data, error, reload } = useApi<Action[]>("/actions", { status: "pending_approval" }, 15000);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [reasons, setReasons] = useState<Record<string, string>>({});

  async function decide(a: Action, kind: "approve" | "reject") {
    setBusy(a.id);
    setErr(null);
    try {
      await post(`/actions/${a.id}/${kind}`, kind === "reject" ? { reason: reasons[a.id] || null } : undefined);
    } catch (ex) {
      setErr(`${e(a.tool)}: ${(ex as Error).message}`);
    } finally {
      setBusy(null);
      reload();
    }
  }

  return (
    <div className="space-y-4 p-6">
      <h1 className="text-xl font-semibold">{t.approvals}</h1>
      <ErrorNote message={error ?? err} />
      {!data ? <Loading /> : data.length === 0 ? (
        <p className="text-sm text-slate-400">{t.empty}</p>
      ) : (
        <ul className="space-y-3">
          {data.map((a) => (
            <li key={a.id} className="rounded-lg bg-white p-4 shadow-sm ring-1 ring-slate-200">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-medium">{e(a.tool)}</div>
                  <div className="text-xs text-slate-500">{fmtDate(a.created_at)} · {a.requested_by_type === "ai" ? t.fromAI : t.fromAgent}</div>
                </div>
                <Link href={`/tickets/${a.ticket_id}`} className="text-sm text-sky-700 hover:underline">{t.conversation} →</Link>
              </div>
              <pre className="ltr mt-2 overflow-x-auto rounded bg-slate-50 p-2 text-xs">{JSON.stringify(a.inputs, null, 1)}</pre>
              {a.policy_reason && <p className="ltr mt-1 text-start text-xs text-slate-500">{t.policy}: {a.policy_reason}</p>}
              <div className="mt-3 flex flex-wrap gap-2">
                <Button variant="primary" disabled={busy === a.id} onClick={() => decide(a, "approve")}>{t.approve}</Button>
                <input className={cx(fieldBase, "w-64")} placeholder={t.why} value={reasons[a.id] ?? ""} onChange={(ev) => setReasons((r) => ({ ...r, [a.id]: ev.target.value }))} />
                <Button disabled={busy === a.id} onClick={() => decide(a, "reject")}>{t.reject}</Button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
