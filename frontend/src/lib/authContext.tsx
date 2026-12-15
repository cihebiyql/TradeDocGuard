"use client";

import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { apiFetch, clearAllDrafts, readCookie, registerReauthHandler } from "./api";
import type { QuotaSettingsDTO, UserDTO } from "./types";
import { ReauthModal } from "@/components/ReauthModal";

interface AuthContextValue {
  user: UserDTO | null;
  quota: QuotaSettingsDTO | null;
  loading: boolean;
  refreshAuth: () => Promise<UserDTO | null>;
  refreshQuota: () => Promise<QuotaSettingsDTO | null>;
  setUserDirect: (u: UserDTO | null) => void;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue>({
  user: null,
  quota: null,
  loading: true,
  refreshAuth: async () => null,
  refreshQuota: async () => null,
  setUserDirect: () => {},
  logout: async () => {},
});

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname() || "/";
  const [user, setUser] = useState<UserDTO | null>(null);
  const [quota, setQuota] = useState<QuotaSettingsDTO | null>(null);
  const [loading, setLoading] = useState(true);
  const [reauthOpen, setReauthOpen] = useState(false);
  const reauthResolverRef = useRef<((ok: boolean) => void) | null>(null);
  const userRef = useRef<UserDTO | null>(null);
  userRef.current = user;

  const refreshQuota = useCallback(async (): Promise<QuotaSettingsDTO | null> => {
    try {
      const q = await apiFetch<QuotaSettingsDTO>("/api/v1/settings/quota", { skipReauth: true });
      setQuota(q);
      return q;
    } catch {
      return null;
    }
  }, []);

  const refreshAuth = useCallback(async (): Promise<UserDTO | null> => {
    try {
      const data = await apiFetch<{ user: UserDTO }>("/api/v1/auth/me", { skipReauth: true });
      setUser(data.user);
      void refreshQuota();
      return data.user;
    } catch {
      setUser(null);
      setQuota(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, [refreshQuota]);

  useEffect(() => {
    const isPublicRoute =
      pathname === "/" ||
      pathname.startsWith("/login") ||
      pathname.startsWith("/audits/demo") ||
      pathname.startsWith("/pay/");
    if (isPublicRoute && !readCookie("tdg_csrf")) {
      setLoading(false);
      return;
    }
    void refreshAuth();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    registerReauthHandler(() => {
      // Only trigger in-page keep-alive modal when an active user session expired;
      // unauthenticated first-time visits should fall through to /login?redirect=...
      if (!userRef.current) {
        return Promise.resolve(false);
      }
      return new Promise<boolean>((resolve) => {
        reauthResolverRef.current = resolve;
        setReauthOpen(true);
      });
    });
    return () => {
      registerReauthHandler(null);
    };
  }, []);

  const handleReauthSuccess = useCallback(
    (u: UserDTO) => {
      setUser(u);
      setReauthOpen(false);
      void refreshQuota();
      reauthResolverRef.current?.(true);
      reauthResolverRef.current = null;
    },
    [refreshQuota]
  );

  const handleAbandonAndSwitch = useCallback(() => {
    clearAllDrafts();
    setReauthOpen(false);
    setUser(null);
    setQuota(null);
    reauthResolverRef.current?.(false);
    reauthResolverRef.current = null;
    router.push("/login");
  }, [router]);

  const logout = useCallback(async () => {
    clearAllDrafts();
    try {
      await apiFetch("/api/v1/auth/logout", { method: "POST", skipReauth: true });
    } catch {
      // ignore
    }
    setUser(null);
    setQuota(null);
    router.push("/login");
  }, [router]);

  return (
    <AuthContext.Provider
      value={{
        user,
        quota,
        loading,
        refreshAuth,
        refreshQuota,
        setUserDirect: setUser,
        logout,
      }}
    >
      {children}
      {reauthOpen && (
        <ReauthModal
          email={user?.email || ""}
          onSuccess={handleReauthSuccess}
          onAbandonSwitch={handleAbandonAndSwitch}
        />
      )}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}
