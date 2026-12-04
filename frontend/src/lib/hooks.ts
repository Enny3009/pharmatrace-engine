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

  return [state, set] as const;
}

/** Strips empty filter values so they are not sent as query params. */
export function clean<T extends Record<string, unknown>>(obj: T): Partial<T> {
  return Object.fromEntries(Object.entries(obj).filter(([, v]) => v !== "" && v !== undefined && v !== null)) as Partial<T>;
}

/* Lookups reused by many forms (cached for a minute). */
export function useWarehouses() {
  return useQuery({
    queryKey: ["lookup", "warehouses"],
    queryFn: () => unwrap(api.GET("/api/v1/warehouses", { params: { query: { limit: 100 } } })),
    staleTime: 60_000,
  });
}

export function useProducts() {
  return useQuery({
    queryKey: ["lookup", "products"],
    queryFn: () => unwrap(api.GET("/api/v1/products", { params: { query: { limit: 100 } } })),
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

export function useUsers() {
  return useQuery({
    queryKey: ["lookup", "users"],
    queryFn: () => unwrap(api.GET("/api/v1/users", { params: { query: { limit: 100, is_active: true } } })),
    staleTime: 60_000,
  });
}

/** Flattens warehouse -> locations into one labelled option list. */
export function useLocationOptions() {
  const { data } = useWarehouses();
  return React.useMemo(
    () =>
      (data?.items ?? []).flatMap((w) =>
        w.storage_locations.map((l) => ({
          id: l.id,
          warehouseId: w.id,
          label: `${w.code} / ${l.code}`,
          zone: l.temperature_zone,
        })),
      ),
    [data],
  );
}

export function useLabels() {
  const products = useProducts();
  const locations = useLocationOptions();
  const productLabel = React.useCallback(
    (id: string) => {
      const p = products.data?.items.find((x) => x.id === id);
      return p ? `${p.sku} · ${p.name}` : id.slice(0, 8);
    },
    [products.data],
  );
  const locationLabel = React.useCallback(
    (id: string) => locations.find((l) => l.id === id)?.label ?? id.slice(0, 8),
    [locations],
  );
  return { productLabel, locationLabel };
}
