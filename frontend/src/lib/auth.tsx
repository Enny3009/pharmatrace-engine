"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import * as React from "react";

import { type Schemas, api, unwrap } from "@/lib/api/client";

export type Me = Schemas["UserProfileRead"];

export const meQueryKey = ["auth", "me"] as const;

const noop = () => () => {};

/**
 * False while React is matching the server-rendered HTML, true afterwards. Anything that depends
 * on browser-only state (the signed-in user, the saved theme) must render the server's version
 * until then, or the page fails to hydrate.
 */
export function useHydrated(): boolean {
  return React.useSyncExternalStore(
    noop,
    () => true,
    () => false,
  );
}

export function useMe() {
  const hydrated = useHydrated();
  const query = useQuery({
    queryKey: meQueryKey,
    queryFn: () => unwrap(api.GET("/api/v1/auth/me")),
    staleTime: 60_000,
  });
  return hydrated ? query : { ...query, data: undefined };
}

/**
 * Permission checks mirror the backend's RBAC so the UI only offers actions the user may take.
 * The backend remains the authority: hidden buttons are UX, the API still enforces every rule.
 */
export function useCan(...permissions: string[]): boolean {
  const { data } = useMe();
  if (!data) return false;
  const granted = new Set(data.permissions ?? []);
  return permissions.every((p) => granted.has(p));
}

export function Can({
  perm,
  children,
  fallback = null,
}: {
  perm: string | string[];
  children: React.ReactNode;
  fallback?: React.ReactNode;
}) {
  const allowed = useCan(...(Array.isArray(perm) ? perm : [perm]));
  return <>{allowed ? children : fallback}</>;
}

export async function signIn(email: string, password: string): Promise<Response> {
  return fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
}

export function useSignOut() {
  const router = useRouter();
  const queryClient = useQueryClient();
  return React.useCallback(async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    queryClient.clear();
    router.replace("/login");
    router.refresh();
  }, [queryClient, router]);
}
