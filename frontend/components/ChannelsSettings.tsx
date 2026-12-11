"use client";

import { useState } from "react";

import { Badge, Button, Card, cx, ErrorNote, Field, inputCls, Loading } from "@/components/ui";
import { API_BASE, post } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";

type Channel = { id: string; type: "email" | "webchat" | "api"; name: string; is_active: boolean; has_ingest_key: boolean };
type WithKey = { channel: Channel; ingest_key: string; ingest_url: string };

const SAMPLE: Record<string, object> = {
  webchat: { session_id: "test-1", visitor: { id: "C-100", email: "customer@example.com" }, text: "مرحبا، عندي سؤال عن الشحن" },
  email: { message_id: "<test-1@example.com>", from_email: "customer@example.com", from_name: "Customer", subject: "Shipping question", text: "Hi, how long does shipping take?" },
  api: { customer: { external_id: "C-100", email: "customer@example.com" }, text: "Hello, I have a question" },
};

function Copy({ text }: { text: string }) {
  const { t } = useI18n();
  const [done, setDone] = useState(false);
  return (
    <Button variant="ghost" type="button" onClick={async () => { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); }}>
      {done ? t.copied : t.copy}
    </Button>
  );
}

export function ChannelsSettings({ readOnly }: { readOnly: boolean }) {
  const { t, e } = useI18n();
  const { data, error, reload } = useApi<Channel[]>("/channels");
  const [fresh, setFresh] = useState<WithKey | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [type, setType] = useState("webchat");
  const [name, setName] = useState("");

  async function run(fn: () => Promise<WithKey>) {
    setErr(null);
    try {
      setFresh(await fn());
      reload();
    } catch (ex) {
      setErr((ex as Error).message);
    }
  }

  if (error) return <ErrorNote message={error} />;
  if (!data) return <Loading />;
  const url = (id: string) => `${API_BASE}/api/v1/ingest/${id}`;

  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600">{t.channelsHint}</p>
      <ErrorNote message={err} />

      {fresh && (
        <Card title={`${fresh.channel.name} — ${t.key}`} className="ring-2 ring-amber-300">
          <p className="mb-2 text-sm font-medium text-amber-800">{t.keyOnce}</p>
          <div className="flex items-center gap-2">
            <code className="ltr flex-1 overflow-x-auto rounded bg-slate-900 px-3 py-2 text-sm text-emerald-300">{fresh.ingest_key}</code>
            <Copy text={fresh.ingest_key} />
          </div>
          <div className="mt-4 text-sm font-medium">{t.tryIt}</div>
          {(() => {
            const cmd = `curl -X POST ${url(fresh.channel.id)} -H "X-Ingest-Key: ${fresh.ingest_key}" -H "content-type: application/json" -d '${JSON.stringify(SAMPLE[fresh.channel.type])}'`;
            return (
              <div className="mt-1 flex items-start gap-2">
                <pre className="ltr flex-1 overflow-x-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-2 text-xs">{cmd}</pre>
                <Copy text={cmd} />
              </div>
            );
          })()}
          <Button className="mt-3" onClick={() => setFresh(null)}>{t.close}</Button>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
        <Card title={t.channels}>
          <ul className="divide-y divide-slate-100">
            {data.map((c) => (
              <li key={c.id} className="space-y-1.5 py-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="font-medium" dir="auto">{c.name}</span>
                    <Badge>{e(c.type)}</Badge>
                    <Badge tone={c.has_ingest_key ? "green" : "yellow"}>{c.has_ingest_key ? t.hasKey : t.noKey}</Badge>
                  </div>
                  {!readOnly && (
                    <Button variant={c.has_ingest_key ? "secondary" : "primary"}
                      onClick={() => (!c.has_ingest_key || window.confirm(t.newKeyConfirm)) && run(() => post<WithKey>(`/channels/${c.id}/rotate-key`))}>
                      {c.has_ingest_key ? t.newKey : t.createKey}
                    </Button>
                  )}
                </div>
                <div className="flex items-center gap-2 text-xs text-slate-500">
                  <span>{t.ingestUrl}:</span>
                  <code className="ltr overflow-x-auto rounded bg-slate-50 px-2 py-1">{url(c.id)}</code>
                  <Copy text={url(c.id)} />
                </div>
              </li>
            ))}
          </ul>
        </Card>
        {!readOnly && (
          <Card title={t.addChannel}>
            <form className="space-y-3" onSubmit={(ev) => { ev.preventDefault(); run(() => post<WithKey>("/channels", { type, name })); setName(""); }}>
              <Field label={t.channel}>
                <select className={inputCls} value={type} onChange={(ev) => setType(ev.target.value)}>
                  {["webchat", "email", "api"].map((x) => <option key={x} value={x}>{e(x)}</option>)}
                </select>
              </Field>
              <Field label={t.name}>
                <input dir="auto" className={cx(inputCls)} value={name} onChange={(ev) => setName(ev.target.value)} required />
              </Field>
              <Button variant="primary" className="w-full">{t.addChannel}</Button>
            </form>
          </Card>
        )}
      </div>
    </div>
  );
}
