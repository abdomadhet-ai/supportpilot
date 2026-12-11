"use client";

import { useRef, useState } from "react";

import { Auto, Badge, Button, Card, cx, EnumBadge, ErrorNote, Field, inputCls, Loading } from "@/components/ui";
import { api, post } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useApi } from "@/lib/hooks";
import { useI18n } from "@/lib/i18n";
import type { KBDocument, KBGap } from "@/lib/types";

type Hit = { title: string; content: string; similarity: number; document_id: string };

export default function KBPage() {
  const { t, e, fmtDate } = useI18n();
  const { user } = useAuth();
  const canEdit = user?.role !== "agent";
  const [tab, setTab] = useState<"docs" | "gaps" | "search">("docs");
  const docs = useApi<KBDocument[]>("/kb/documents", undefined, 8000);
  const gaps = useApi<KBGap[]>(canEdit ? "/kb/gaps" : null, { include_resolved: "true" });
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  async function run(fn: () => Promise<unknown>, ok?: string) {
    setErr(null);
    setMsg(null);
    try {
      await fn();
      if (ok) setMsg(ok);
      docs.reload();
      gaps.reload();
    } catch (ex) {
      setErr((ex as Error).message);
    }
  }

  const openGaps = gaps.data?.filter((g) => !g.resolved) ?? [];

  return (
    <div className="space-y-4 p-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-semibold">{t.knowledgeBase}</h1>
        <div className="flex gap-1 rounded-lg bg-slate-100 p-1 text-sm">
          {([["docs", t.documents], ...(canEdit ? [["gaps", `${t.gaps} (${openGaps.length})`]] : []), ["search", t.testSearch]] as [typeof tab, string][]).map(([k, label]) => (
            <button key={k} onClick={() => setTab(k)} className={cx("rounded-md px-3 py-1", tab === k ? "bg-white font-medium shadow-sm" : "text-slate-600")}>{label}</button>
          ))}
        </div>
      </div>
      <ErrorNote message={err ?? docs.error} />
      {msg && <p className="rounded-md bg-sky-50 px-3 py-2 text-sm text-sky-800">{msg}</p>}

      {tab === "docs" && (
        <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
          <div className="overflow-x-auto rounded-lg bg-white shadow-sm ring-1 ring-slate-200">
            {!docs.data ? <Loading /> : (
              <table className="w-full text-sm">
                <thead className="bg-slate-50 text-xs text-slate-500">
                  <tr>{[t.title, "", t.version, t.chunks, t.status, t.created, ""].map((h, i) => <th key={i} className="px-3 py-2 text-start font-medium">{h}</th>)}</tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {docs.data.length === 0 && <tr><td colSpan={7} className="px-3 py-8 text-center text-slate-400">{t.empty}</td></tr>}
                  {docs.data.map((d) => (
                    <tr key={d.id}>
                      <td className="min-w-48 px-3 py-2 font-medium" dir="auto">{d.title}</td>
                      <td className="px-3 py-2 space-x-1">
                        <Badge>{e(d.source_type)}</Badge>
                        {d.language && <Badge tone="blue">{d.language}</Badge>}
                      </td>
                      <td className="px-3 py-2 tabular-nums">v{d.version}</td>
                      <td className="px-3 py-2 tabular-nums">{d.chunk_count}</td>
                      <td className="px-3 py-2"><Badge tone={d.status === "indexed" ? "green" : d.status === "failed" ? "red" : "yellow"}>{e(d.status)}</Badge></td>
                      <td className="whitespace-nowrap px-3 py-2 text-xs text-slate-500">{fmtDate(d.updated_at)}</td>
                      <td className="whitespace-nowrap px-3 py-2">
                        {canEdit && (
                          <div className="flex gap-1">
                            <NewVersion doc={d} onUpload={(fd) => run(() => post("/kb/documents", fd), t.saved)} />
                            <Button variant="ghost" onClick={() => run(() => post(`/kb/documents/${d.id}/reindex`), t.saved)}>{t.reindex}</Button>
                            <Button variant="ghost" onClick={() => run(() => post(`/kb/documents/${d.id}/archive`), t.saved)}>{t.archive}</Button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          {canEdit && <AddContent run={run} />}
        </div>
      )}

      {tab === "gaps" && (
        <Card title={t.gaps}>
          <p className="mb-3 text-sm text-slate-500">{t.gapsHint}</p>
          {!gaps.data ? <Loading /> : (
            <ul className="divide-y divide-slate-100">
              {gaps.data.length === 0 && <li className="py-4 text-sm text-slate-400">{t.empty}</li>}
              {gaps.data.map((g) => (
                <li key={g.id} className={cx("flex items-start justify-between gap-3 py-3", g.resolved && "opacity-50")}>
                  <div className="min-w-0 space-y-1">
                    <Auto className="text-sm">{g.query}</Auto>
                    <div className="flex flex-wrap gap-2 text-xs text-slate-500">
                      {g.category && <EnumBadge kind="plain" value={g.category} />}
                      {g.best_score != null && <span>{t.bestScore}: {Math.round(g.best_score * 100)}%</span>}
                      <span>{fmtDate(g.created_at)}</span>
                      {g.ticket_id && <a className="text-sky-700 hover:underline" href={`/tickets/${g.ticket_id}`}>{t.conversation}</a>}
                    </div>
                  </div>
                  {!g.resolved && canEdit && <Button onClick={() => run(() => post(`/kb/gaps/${g.id}/resolve`))}>{t.markResolved}</Button>}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {tab === "search" && <SearchTester />}
    </div>
  );
}

function NewVersion({ doc, onUpload }: { doc: KBDocument; onUpload: (fd: FormData) => void }) {
  const { t } = useI18n();
  const ref = useRef<HTMLInputElement>(null);
  if (doc.source_type !== "upload") return null;
  return (
    <>
      <input ref={ref} type="file" hidden accept=".pdf,.docx,.md,.markdown,.html,.htm,.txt" onChange={(ev) => {
        const file = ev.target.files?.[0];
        if (!file) return;
        const fd = new FormData();
        fd.append("file", file);
        fd.append("replaces", doc.id);
        onUpload(fd);
        ev.target.value = "";
      }} />
      <Button variant="ghost" onClick={() => ref.current?.click()}>{t.newVersion}</Button>
    </>
  );
}

function AddContent({ run }: { run: (fn: () => Promise<unknown>, ok?: string) => Promise<void> }) {
  const { t } = useI18n();
  const [mode, setMode] = useState<"file" | "faq" | "url">("file");
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [language, setLanguage] = useState("");
  const [tags, setTags] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [url, setUrl] = useState("");

  async function submit(ev: React.FormEvent) {
    ev.preventDefault();
    if (mode === "file" && file) {
      const fd = new FormData();
      fd.append("file", file);
      if (title) fd.append("title", title);
      if (language) fd.append("language", language);
      if (tags) fd.append("tags", tags);
      await run(() => post("/kb/documents", fd), t.saved);
      setFile(null);
      setTitle("");
    } else if (mode === "faq") {
      await run(() => post("/kb/faq", { question, answer, language: language || null, tags: tags ? tags.split(",").map((s) => s.trim()) : [] }), t.saved);
      setQuestion("");
      setAnswer("");
    } else if (mode === "url") {
      await run(() => post("/kb/urls", { url, title: title || null, language: language || null }), t.urlStub);
      setUrl("");
    }
  }

  return (
    <Card title={
      <div className="flex gap-3 text-sm">
        {([["file", t.upload], ["faq", t.addFaq], ["url", t.importUrl]] as const).map(([k, l]) => (
          <button key={k} type="button" onClick={() => setMode(k)} className={mode === k ? "font-semibold text-sky-700" : "font-normal text-slate-500"}>{l}</button>
        ))}
      </div>
    }>
      <form onSubmit={submit} className="space-y-3">
        {mode === "file" && (
          <Field label={t.upload} hint={t.uploadHint}>
            <input type="file" accept=".pdf,.docx,.md,.markdown,.html,.htm,.txt" className="block w-full text-sm" onChange={(ev) => setFile(ev.target.files?.[0] ?? null)} />
          </Field>
        )}
        {mode === "faq" && (
          <>
            <Field label={t.question}><input dir="auto" className={inputCls} value={question} onChange={(ev) => setQuestion(ev.target.value)} required minLength={3} /></Field>
            <Field label={t.answer}><textarea dir="auto" rows={5} className={inputCls} value={answer} onChange={(ev) => setAnswer(ev.target.value)} required /></Field>
          </>
        )}
        {mode === "url" && (
          <Field label="URL"><input dir="ltr" type="url" className={inputCls} value={url} onChange={(ev) => setUrl(ev.target.value)} required /></Field>
        )}
        {mode !== "faq" && (
          <Field label={t.title}><input dir="auto" className={inputCls} value={title} onChange={(ev) => setTitle(ev.target.value)} /></Field>
        )}
        <div className="grid grid-cols-2 gap-2">
          <Field label="Language">
            <select className={inputCls} value={language} onChange={(ev) => setLanguage(ev.target.value)}>
              <option value="">—</option><option value="ar">العربية</option><option value="en">English</option>
            </select>
          </Field>
          {mode !== "url" && <Field label="Tags"><input className={inputCls} value={tags} onChange={(ev) => setTags(ev.target.value)} placeholder="a, b" /></Field>}
        </div>
        <Button variant="primary" disabled={mode === "file" && !file}>{t.save}</Button>
      </form>
    </Card>
  );
}

function SearchTester() {
  const { t } = useI18n();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  return (
    <Card title={t.testSearch}>
      <form className="mb-4 flex gap-2" onSubmit={async (ev) => {
        ev.preventDefault();
        setErr(null);
        try { setHits(await api<Hit[]>("/kb/search", { query: { q, k: "5" } })); } catch (ex) { setErr((ex as Error).message); }
      }}>
        <input dir="auto" className={inputCls} value={q} onChange={(ev) => setQ(ev.target.value)} placeholder={t.question} />
        <Button variant="primary" disabled={!q.trim()}>{t.search}</Button>
      </form>
      <ErrorNote message={err} />
      <ul className="space-y-3">
        {hits?.length === 0 && <li className="text-sm text-slate-400">{t.empty}</li>}
        {hits?.map((h, i) => (
          <li key={i} className="rounded-md p-3 ring-1 ring-slate-200">
            <div className="mb-1 flex justify-between text-sm">
              <span className="font-medium" dir="auto">{h.title}</span>
              <Badge tone={h.similarity >= 0.3 ? "green" : "gray"}>{t.similarity} {Math.round(h.similarity * 100)}%</Badge>
            </div>
            <Auto className="line-clamp-4 text-xs text-slate-600">{h.content}</Auto>
          </li>
        ))}
      </ul>
    </Card>
  );
}
