"use client";

import type { ButtonHTMLAttributes, ReactNode } from "react";

import { useI18n } from "@/lib/i18n";

export function cx(...c: (string | false | null | undefined)[]) {
  return c.filter(Boolean).join(" ");
}

const tones = {
  gray: "bg-slate-100 text-slate-700 ring-slate-200",
  blue: "bg-sky-50 text-sky-700 ring-sky-200",
  green: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  yellow: "bg-amber-50 text-amber-800 ring-amber-200",
  orange: "bg-orange-50 text-orange-700 ring-orange-200",
  red: "bg-rose-50 text-rose-700 ring-rose-200",
  purple: "bg-violet-50 text-violet-700 ring-violet-200",
} as const;
export type Tone = keyof typeof tones;

export function Badge({ tone = "gray", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={cx("inline-flex items-center whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", tones[tone])}>
      {children}
    </span>
  );
}

const PRIORITY_TONE: Record<string, Tone> = { urgent: "red", high: "orange", medium: "yellow", low: "gray" };
const STATUS_TONE: Record<string, Tone> = {
  new: "blue", open: "blue", escalated: "red", pending_approval: "purple",
  pending_customer: "gray", resolved: "green", closed: "gray",
};
const SLA_TONE: Record<string, Tone> = { ok: "green", at_risk: "yellow", breached: "red", met: "green", none: "gray" };
const ACTION_TONE: Record<string, Tone> = {
  executed: "green", approved: "green", pending_approval: "purple", rejected: "gray",
  forbidden: "red", failed: "red", proposed: "blue",
};

export function EnumBadge({ kind, value }: { kind: "priority" | "status" | "sla" | "action" | "plain"; value: string | null }) {
  const { e } = useI18n();
  if (!value) return <span className="text-slate-400">—</span>;
  const map = { priority: PRIORITY_TONE, status: STATUS_TONE, sla: SLA_TONE, action: ACTION_TONE, plain: {} }[kind];
  return <Badge tone={(map as Record<string, Tone>)[value] ?? "gray"}>{e(value)}</Badge>;
}

const variants = {
  primary: "bg-sky-600 text-white hover:bg-sky-700 disabled:bg-sky-300",
  secondary: "bg-white text-slate-700 ring-1 ring-inset ring-slate-300 hover:bg-slate-50 disabled:text-slate-400",
  danger: "bg-rose-600 text-white hover:bg-rose-700 disabled:bg-rose-300",
  ghost: "text-slate-600 hover:bg-slate-100",
} as const;

export function Button({ variant = "secondary", className, ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: keyof typeof variants }) {
  return (
    <button
      {...props}
      className={cx("inline-flex items-center justify-center gap-1 rounded-md px-3 py-1.5 text-sm font-medium transition disabled:cursor-not-allowed", variants[variant], className)}
    />
  );
}

export function Card({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("rounded-lg bg-white shadow-sm ring-1 ring-slate-200", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
          <h2 className="text-sm font-semibold text-slate-800">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export const fieldBase =
  "rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm shadow-sm focus:border-sky-500 focus:outline-none focus:ring-1 focus:ring-sky-500";
export const inputCls = `${fieldBase} w-full`;

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block space-y-1">
      <span className="text-xs font-medium text-slate-600">{label}</span>
      {children}
      {hint && <span className="block text-xs text-slate-400">{hint}</span>}
    </label>
  );
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return <p className="rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-700">{message}</p>;
}

export function Loading() {
  const { t } = useI18n();
  return <p className="p-6 text-sm text-slate-500">{t.loading}</p>;
}

export function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.round(value * 100);
  const color = value >= 0.85 ? "bg-emerald-500" : value >= 0.6 ? "bg-amber-500" : "bg-rose-500";
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-24 overflow-hidden rounded-full bg-slate-200">
        <div className={cx("h-full", color)} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs tabular-nums text-slate-600">{pct}%</span>
    </div>
  );
}

/** Text that may be Arabic or English: let the browser pick direction per block. */
export function Auto({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div dir="auto" className={cx("whitespace-pre-wrap break-words", className)}>
      {children}
    </div>
  );
}
