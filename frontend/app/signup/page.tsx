"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button, ErrorNote, Field, inputCls } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

/** "My Store!" -> "my-store" */
function toSlug(name: string) {
  return name.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 32);
}

export default function SignupPage() {
  const { signup } = useAuth();
  const { t, locale, setLocale } = useI18n();
  const router = useRouter();
  const [f, setF] = useState({ company_name: "", workspace: "", full_name: "", email: "", password: "" });
  const [slugEdited, setSlugEdited] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const set = (k: keyof typeof f) => (ev: React.ChangeEvent<HTMLInputElement>) => {
    const v = ev.target.value;
    setF((s) => ({ ...s, [k]: v, ...(k === "company_name" && !slugEdited ? { workspace: toSlug(v) } : {}) }));
  };

  async function submit(ev: React.FormEvent) {
    ev.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signup({ ...f, workspace: f.workspace.trim(), email: f.email.trim(), preferred_locale: locale });
      router.replace("/settings?tab=channels");
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      setError(status === 409 ? t.workspaceTaken : status === 429 ? t.tooManyAttempts : (err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <form onSubmit={submit} className="w-full max-w-md space-y-4 rounded-xl bg-white p-6 shadow-sm ring-1 ring-slate-200">
        <div className="flex items-center justify-between">
          <h1 className="text-xl font-bold text-sky-700">{t.createWorkspace}</h1>
          <button type="button" className="text-xs text-sky-700 hover:underline" onClick={() => setLocale(locale === "ar" ? "en" : "ar")}>
            {t.language}
          </button>
        </div>
        <p className="text-sm text-slate-500">{t.createWorkspaceHint}</p>
        <Field label={t.companyName}>
          <input className={inputCls} dir="auto" value={f.company_name} onChange={set("company_name")} required minLength={2} />
        </Field>
        <Field label={t.workspace} hint={t.workspaceHint}>
          <input className={inputCls} dir="ltr" value={f.workspace} required minLength={3} maxLength={32} pattern="[a-z0-9](?:[a-z0-9\-]*[a-z0-9])?"
            onChange={(ev) => { setSlugEdited(true); setF((s) => ({ ...s, workspace: ev.target.value.toLowerCase() })); }} />
        </Field>
        <Field label={t.yourName}>
          <input className={inputCls} dir="auto" value={f.full_name} onChange={set("full_name")} required />
        </Field>
        <Field label={t.email}>
          <input className={inputCls} dir="ltr" type="email" autoComplete="username" value={f.email} onChange={set("email")} required />
        </Field>
        <Field label={t.password} hint={t.passwordHint}>
          <input className={inputCls} dir="ltr" type="password" autoComplete="new-password" minLength={10} value={f.password} onChange={set("password")} required />
        </Field>
        <ErrorNote message={error} />
        <Button variant="primary" className="w-full" disabled={busy}>{t.create}</Button>
        <Link href="/login" className="block text-center text-sm text-sky-700 hover:underline">{t.haveAccount}</Link>
      </form>
    </div>
  );
}
