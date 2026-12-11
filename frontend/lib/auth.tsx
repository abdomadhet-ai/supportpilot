"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";

import { api, getToken, post, setToken } from "./api";
import type { User } from "./types";

type Ctx = {
  user: User | null;
  ready: boolean;
  login: (tenant: string, email: string, password: string) => Promise<void>;
  logout: () => void;
};

const AuthContext = createContext<Ctx | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    if (!getToken()) {
      setReady(true);
      return;
    }
    api<User>("/auth/me")
      .then(setUser)
      .catch(() => setToken(null))
      .finally(() => setReady(true));
  }, []);

  const login = useCallback(async (tenant: string, email: string, password: string) => {
    const res = await post<{ access_token: string }>("/auth/login", { tenant, email, password });
    setToken(res.access_token);
    setUser(await api<User>("/auth/me"));
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    window.location.href = "/login";
  }, []);

  return <AuthContext.Provider value={{ user, ready, login, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth(): Ctx {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
