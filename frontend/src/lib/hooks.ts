"use client";

import { useQuery } from "@tanstack/react-query";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import * as React from "react";

import { api, unwrap } from "@/lib/api/client";

/** Keeps list filters and the current page in the URL, so views are shareable and survive reloads. */
export function useUrlState<T extends Record<string, string>>(defaults: T) {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  const state = React.useMemo(() => {
    const out = { ...defaults };
    for (const key of Object.keys(defaults)) {
      const v = params.get(key);
      if (v !== null) (out as Record<string, string>)[key] = v;
    }
    return out;
  }, [params, defaults]);

  const set = React.useCallback(
    (patch: Partial<T>) => {
      const next = new URLSearchParams(params.toString());
      for (const [k, v] of Object.entries(patch)) {
        if (v === undefined || v === "" || v === defaults[k]) next.delete(k);
        else next.set(k, String(v));
      }
      if (!("page" in patch)) next.delete("page");
      router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
    },
    [params, router, pathname, defaults],
  );

  /** Keys that describe where you are (page, selected row, tab), not what you filtered by. */
  const NAV_KEYS = ["page", "selected", "tab"];
  const isFiltered = React.useMemo(
    () => Object.keys(defaults).some((k) => !NAV_KEYS.includes(k) && state[k] !== defaults[k]),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [state, defaults],
  );
  const reset = React.useCallback(() => {
    const next = new URLSearchParams(params.toString());
    for (const k of Object.keys(defaults)) if (!NAV_KEYS.includes(k)) next.delete(k);
    next.delete("page");
    router.replace(`${pathname}${next.size ? `?${next}` : ""}`, { scroll: false });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params, router, pathname, defaults]);

  return [state, set, { isFiltered, reset }] as const;
}

/** Strips empty filter values so they are not sent as query params. */
export function clean<T extends Record<string, unknown>>(obj: T): Partial<T> {
  return Object.fromEntries(Object.entries(obj).filter(([, v]) => v !== "" && v !== undefined && v !== null)) as Partial<T>;
}

/*
 * Lookups reused by many screens (cached for a minute).
 * scope "active" feeds pickers and filters (you can only choose live records);
 * scope "all" feeds name labels, so history still shows names after a record is deactivated.
 */
type Scope = "active" | "all";

export function useWarehouses(scope: Scope = "active") {
  return useQuery({
    queryKey: ["lookup", "warehouses", scope],
    queryFn: () => unwrap(api.GET("/api/v1/warehouses", { params: { query: { limit: 100, status: scope === "all" ? "ALL" : "ACTIVE" } } })),
    staleTime: 60_000,
  });
}

export function useProducts(scope: Scope = "active") {
  return useQuery({
    queryKey: ["lookup", "products", scope],
    queryFn: () => unwrap(api.GET("/api/v1/products", { params: { query: { limit: 100, status: scope === "all" ? "ALL" : "ACTIVE" } } })),
    staleTime: 60_000,
  });
}

export function useSuppliers(onlyApproved = false) {
  return useQuery({
    queryKey: ["lookup", "suppliers", onlyApproved],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/suppliers", {
          params: { query: { limit: 100, ...(onlyApproved ? { compliance_status: "APPROVED", status: "ACTIVE" } : {}) } },
        }),
      ),
    staleTime: 60_000,
  });
}

/**
 * Everyone in the organization, from the directory every signed-in user may read.
 * `items` holds active people (for pickers); `all` also holds deactivated ones (for names on old records).
 */
export function useUsers() {
  return useQuery({
    queryKey: ["lookup", "users"],
    queryFn: () => unwrap(api.GET("/api/v1/users/directory")),
    staleTime: 60_000,
    select: (all) => ({ items: all.filter((u) => u.is_active), all }),
  });
}

/** Resolves a user id to "First Last". */
export function useUserName() {
  const users = useUsers();
  return (id: string | null | undefined) => {
    if (!id) return "-";
    const u = users.data?.all.find((x) => x.id === id);
    return u ? `${u.first_name} ${u.last_name}` : users.isLoading ? "…" : "Unknown user";
  };
}

/** Batch records for a set of ids (for showing batch numbers in lists that only carry ids). */
export function useBatchesById(ids: string[]) {
  const unique = React.useMemo(() => [...new Set(ids)].sort(), [ids]);
  return useQuery({
    queryKey: ["batches", "byIds", unique],
    queryFn: async () => {
      const results = await Promise.all(
        unique.map((id) => unwrap(api.GET("/api/v1/batches/{id}", { params: { path: { id } } })).catch(() => null)),
      );
      return Object.fromEntries(results.filter((b) => b !== null).map((b) => [b.id, b]));
    },
    enabled: unique.length > 0,
    staleTime: 60_000,
  });
}

/** Flattens warehouse -> locations into one labelled option list. */
export function useLocationOptions(scope: Scope = "active") {
  const { data } = useWarehouses(scope);
  return React.useMemo(
    () =>
      (data?.items ?? []).flatMap((w) =>
        w.storage_locations
          .filter((l) => scope === "all" || l.status === "ACTIVE")
          .map((l) => ({
            id: l.id,
            warehouseId: w.id,
            label: `${w.code} / ${l.code}`,
            zone: l.temperature_zone,
          })),
      ),
    [data, scope],
  );
}

export function useLabels() {
  const products = useProducts("all");
  const locations = useLocationOptions("all");
  const productLabel = React.useCallback(
    (id: string) => {
      const p = products.data?.items.find((x) => x.id === id);
      return p ? `${p.sku} · ${p.name}` : id.slice(0, 8);
    },
    [products.data],
  );
  const product = React.useCallback(
    (id: string) => {
      const p = products.data?.items.find((x) => x.id === id);
      return { name: p?.name ?? "Unknown product", sku: p?.sku ?? id.slice(0, 8) };
    },
    [products.data],
  );
  const locationLabel = React.useCallback((id: string) => locations.find((l) => l.id === id)?.label ?? id.slice(0, 8), [locations]);
  return { productLabel, product, locationLabel };
}
