"use client";

import { useState } from "react";

import { Badge, Button, Card, cx, ErrorNote, Field, fieldBase, inputCls, Loading } from "@/components/ui";
import { api, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import type { Role, User } from "@/lib/types";

const ROLES: Role[] = ["admin", "supervisor", "agent"];

function MemberRow({ u, me, readOnly, onSaved, onError }: { u: User; me: boolean; readOnly: boolean; onSaved: () => void; onError: (m: string) => void }) {
  const { t, e } = useI18n();
  const [role, setRole] = useState(u.role);
  const [team, setTeam] = useState(u.team ?? "");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const dirty = role !== u.role || team !== (u.team ?? "");

  async function patch(body: Record<string, unknown>) {
    setBusy(true);
    try {
      await api(`/users/${u.id}`, { method: "PATCH", body: JSON.stringify(body) });
      setPassword("");
      onSaved();
    } catch (err) {
      onError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <tr className={cx(!u.is_active && "opacity-50")}>
      <td className="px-3 py-2">
        <div className="font-medium" dir="auto">{u.full_name}{me && <span className="text-xs text-slate-400"> ({t.you})</span>}</div>
        <div className="ltr text-start text-xs text-slate-500">{u.email}</div>
      </td>
      <td className="px-3 py-2">
        {readOnly || me ? <Badge>{e(u.role)}</Badge> : (
          <select className={cx(fieldBase, "w-auto")} value={role} onChange={(ev) => setRole(ev.target.value as Role)}>
            {ROLES.map((r) => <option key={r} value={r}>{e(r)}</option>)}
          </select>
        )}
      </td>
      <td className="px-3 py-2">
        <input dir="ltr" className={cx(fieldBase, "w-28")} disabled={readOnly} value={team} onChange={(ev) => setTeam(ev.target.value)} />
      </td>
      <td className="px-3 py-2">
        <label className="flex items-center gap-1 text-sm">
          <input type="checkbox" checked={u.is_active} disabled={readOnly || me || busy} onChange={(ev) => patch({ is_active: ev.target.checked })} />
          {t.active}
        </label>
      </td>
      <td className="px-3 py-2">
        {!readOnly && (
          <div className="flex flex-wrap items-center gap-1">
            {dirty && <Button variant="primary" disabled={busy} onClick={() => patch({ role, team: team || null })}>{t.save}</Button>}
            <input dir="ltr" type="password" autoComplete="new-password" placeholder={t.newPassword} className={cx(fieldBase, "w-36")} value={password} onChange={(ev) => setPassword(ev.target.value)} />
            <Button disabled={busy || password.length < 10} onClick={() => patch({ password })}>{t.setPassword}</Button>
          </div>
        )}
      </td>
    </tr>
  );
}

export function TeamSettings({ readOnly }: { readOnly: boolean }) {
  const { t, e } = useI18n();
  const { user } = useAuth();
  const { data, error, reload } = useApi<User[]>("/users");
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [f, setF] = useState({ full_name: "", email: "", password: "", role: "agent" as Role, team: "" });

  async function add(ev: React.FormEvent) {
    ev.preventDefault();
    setErr(null);
    setMsg(null);
    try {
      await post("/users", { ...f, email: f.email.trim(), team: f.team || null });
      setMsg(`${t.saved}: ${f.email}. ${t.memberHint}`);
      setF({ full_name: "", email: "", password: "", role: "agent", team: "" });
      reload();
    } catch (ex) {
      setErr((ex as Error).message);
    }
  }

  if (error) return <ErrorNote message={error} />;
  if (!data) return <Loading />;
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
      <Card title={t.members}>
        <ErrorNote message={err} />
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-xs text-slate-500">
              <tr>{[t.name, t.role, t.team_, "", ""].map((h, i) => <th key={i} className="px-3 py-2 text-start font-medium">{h}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.map((u) => (
                <MemberRow key={`${u.id}${u.role}${u.team}${u.is_active}`} u={u} me={u.id === user?.id} readOnly={readOnly}
                  onSaved={() => { setErr(null); reload(); }} onError={setErr} />
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      {!readOnly && (
        <Card title={t.addMember}>
          <form onSubmit={add} className="space-y-3">
            <Field label={t.name}>
              <input dir="auto" className={inputCls} value={f.full_name} onChange={(ev) => setF({ ...f, full_name: ev.target.value })} required />
            </Field>
            <Field label={t.email}>
              <input dir="ltr" type="email" className={inputCls} value={f.email} onChange={(ev) => setF({ ...f, email: ev.target.value })} required />
            </Field>
            <Field label={t.password} hint={t.passwordHint}>
              <input dir="ltr" type="password" autoComplete="new-password" minLength={10} className={inputCls} value={f.password} onChange={(ev) => setF({ ...f, password: ev.target.value })} required />
            </Field>
            <div className="grid grid-cols-2 gap-2">
              <Field label={t.role}>
                <select className={inputCls} value={f.role} onChange={(ev) => setF({ ...f, role: ev.target.value as Role })}>
                  {ROLES.map((r) => <option key={r} value={r}>{e(r)}</option>)}
                </select>
              </Field>
              <Field label={t.team_}>
                <input dir="ltr" className={inputCls} value={f.team} onChange={(ev) => setF({ ...f, team: ev.target.value })} />
              </Field>
            </div>
            <Button variant="primary" className="w-full">{t.addMember}</Button>
            {msg && <p className="text-sm text-emerald-700">{msg}</p>}
          </form>
        </Card>
      )}
    </div>
  );
}
