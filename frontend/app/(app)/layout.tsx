"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";

import { cx, Loading } from "@/components/ui";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { user, ready, logout } = useAuth();
  const { t, e, locale, setLocale } = useI18n();
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    if (ready && !user) router.replace("/login");
  }, [ready, user, router]);

  if (!ready || !user) return <Loading />;

  const nav = [
    { href: "/inbox", label: t.inbox },
    { href: "/approvals", label: t.approvals },
    { href: "/kb", label: t.knowledgeBase },
    { href: "/analytics", label: t.analytics, roles: ["admin", "supervisor"] },
    { href: "/settings", label: t.settings, roles: ["admin", "supervisor"] },
  ].filter((n) => !n.roles || n.roles.includes(user.role));

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 flex h-screen w-56 shrink-0 flex-col border-e border-slate-200 bg-white">
        <div className="px-4 py-4 text-lg font-bold text-sky-700">{t.appName}</div>
        <nav className="flex-1 space-y-0.5 px-2">
          {nav.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              className={cx(
                "block rounded-md px-3 py-2 text-sm",
                pathname.startsWith(n.href) || (n.href === "/inbox" && pathname.startsWith("/tickets"))
                  ? "bg-sky-50 font-semibold text-sky-700"
                  : "text-slate-600 hover:bg-slate-50",
              )}
            >
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="space-y-2 border-t border-slate-100 p-3 text-xs">
          <div className="truncate font-medium text-slate-700">{user.full_name}</div>
          <div className="text-slate-500">{e(user.role)}{user.team ? ` · ${user.team}` : ""}</div>
          <div className="flex gap-2">
            <button className="text-sky-700 hover:underline" onClick={() => setLocale(locale === "ar" ? "en" : "ar")}>
              {t.language}
            </button>
            <span className="text-slate-300">|</span>
            <button className="text-slate-600 hover:underline" onClick={logout}>{t.logout}</button>
          </div>
        </div>
      </aside>
      <main className="min-w-0 flex-1">{children}</main>
    </div>
  );
}
