"use client";

import { useI18n } from "@/lib/i18n";

export default function AnalyticsPage() {
  const { t } = useI18n();
  return (
    <div className="p-6">
      <h1 className="text-xl font-semibold">{t.analytics}</h1>
      <p className="mt-2 text-sm text-slate-500">{t.comingSoon}</p>
    </div>
  );
}
