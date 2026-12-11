"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Button, ErrorNote, Field, inputCls } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

export default function LoginPage() {
  const { login } = useAuth();
  const { t, locale, setLocale } = useI18n();
  const router = useRouter();
  const [tenant, setTenant] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(ev: React.FormEvent) {
    ev.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(tenant.trim(), email.trim(), password);
      router.replace("/inbox");
    } catch (err) {
      setError(err instanceof ApiError && err.status === 429 ? t.tooManyAttempts : t.loginFailed);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-xl bg-white p-6 shadow-sm ring-1 ring-slate-200">
        <div className="flex items-center justify-between">
          <h1 className="text-xl font-bold text-sky-700">{t.appName}</h1>
          <button type="button" className="text-xs text-sky-700 hover:underline" onClick={() => setLocale(locale === "ar" ? "en" : "ar")}>
            {t.language}
          </button>
        </div>
        <Field label={t.workspace}>
          <input className={inputCls} dir="ltr" value={tenant} onChange={(e) => setTenant(e.target.value)} required />
        </Field>
        <Field label={t.email}>
          <input className={inputCls} dir="ltr" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </Field>
        <Field label={t.password}>
          <input className={inputCls} dir="ltr" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </Field>
        <ErrorNote message={error} />
        <Button variant="primary" className="w-full" disabled={busy}>{t.signIn}</Button>
        <Link href="/signup" className="block text-center text-sm text-sky-700 hover:underline">{t.noAccount}</Link>
      </form>
    </div>
  );
}
