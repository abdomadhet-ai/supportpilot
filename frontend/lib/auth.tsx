"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";

import { api, getToken, post, setToken } from "./api";
import type { User } from "./types";

type Ctx = {
  user: User | null;
  ready: boolean;
  login: (tenant: string, email: string, password: string) => Promise<void>;
  signup: (data: SignupData) => Promise<void>;
  logout: () => void;
};

export type SignupData = {
  company_name: string;
  workspace: string;
  full_name: string;
  email: string;
  password: string;
  preferred_locale: "ar" | "en";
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

  const signup = useCallback(async (data: SignupData) => {
    const res = await post<{ access_token: string }>("/auth/signup", data);
    setToken(res.access_token);
    setUser(await api<User>("/auth/me"));
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    window.location.href = "/login";
  }, []);

  return <AuthContext.Provider value={{ user, ready, login, signup, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth(): Ctx {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth outside AuthProvider");
  return ctx;
}
