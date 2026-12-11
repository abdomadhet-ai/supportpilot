"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "./api";

type Query = Record<string, string | string[] | undefined>;

/** Fetch a GET endpoint; refetches when path/query change; optional polling. */
export function useApi<T>(path: string | null, query?: Query, pollMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const key = path ? path + JSON.stringify(query ?? {}) : null;
  const queryRef = useRef(query);
  queryRef.current = query;

  const reload = useCallback(async () => {
    if (!path) return;
    try {
      setData(await api<T>(path, { query: queryRef.current }));
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  useEffect(() => {
    setLoading(true);
    reload();
    if (!pollMs) return;
    const id = window.setInterval(reload, pollMs);
    return () => window.clearInterval(id);
  }, [reload, pollMs]);

  return { data, error, loading, reload, setData };
}
