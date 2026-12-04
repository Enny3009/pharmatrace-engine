"use client";

import { useQuery } from "@tanstack/react-query";
import {
  AlarmClock,
  Boxes,
  ClipboardCheck,
  FlaskConical,
  PackageX,
  ShieldAlert,
  ShoppingCart,
  Thermometer,
  Truck,
} from "lucide-react";
import Link from "next/link";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { KpiCard } from "@/components/app/kpi";
import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, Skeleton } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { useCan, useMe } from "@/lib/auth";
import { ago, humanize, qty } from "@/lib/utils";

const BUCKET_ORDER = ["EXPIRED", "0-7_DAYS", "8-30_DAYS", "31-60_DAYS", "61-90_DAYS", ">90_DAYS"];
const BUCKET_COLOR: Record<string, string> = {
  EXPIRED: "var(--destructive)",
  "0-7_DAYS": "var(--destructive)",
  "8-30_DAYS": "var(--warning)",
  "31-60_DAYS": "var(--warning)",
  "61-90_DAYS": "var(--info)",
  ">90_DAYS": "var(--success)",
};

export default function DashboardPage() {
  const { data: me } = useMe();
  const canReports = useCan("report.read");
  const canTemp = useCan("temperature.read");
  const canApprovals = useCan("approval.read");

  const summary = useQuery({
    queryKey: ["reports", "summary"],
    queryFn: () => unwrap(api.GET("/api/v1/reports/summary")),
    enabled: canReports,
    refetchInterval: 60_000,
  });
  const expiry = useQuery({
    queryKey: ["reports", "expiry"],
    queryFn: () => unwrap(api.GET("/api/v1/reports/expiry")),
    enabled: canReports,
  });
  const warehouses = useQuery({
    queryKey: ["reports", "warehouses"],
    queryFn: () => unwrap(api.GET("/api/v1/reports/warehouses")),
    enabled: canReports,
  });
  const excursions = useQuery({
    queryKey: ["excursions", "open"],
    queryFn: () => unwrap(api.GET("/api/v1/temperature/excursions", { params: { query: { status: "OPEN", limit: 5 } } })),
    enabled: canTemp,
    refetchInterval: 30_000,
  });
  const pending = useQuery({
    queryKey: ["approvals", "pending", "dashboard"],
    queryFn: () => unwrap(api.GET("/api/v1/approvals/pending", { params: { query: { limit: 5 } } })),
    enabled: canApprovals,
  });

  const s = summary.data;
  const buckets = BUCKET_ORDER.map((b) => ({
    bucket: b.replace("_DAYS", "d").replace("_", " "),
    key: b,
    units: (expiry.data?.rows ?? [])
      .filter((r) => r.expiry_bucket === b)
      .reduce((sum, r) => sum + Number(r.quantity_on_hand ?? 0), 0),
  }));
  const whRows = (warehouses.data?.rows ?? []).map((r) => ({
    code: String(r.code),
    onHand: Number(r.units_on_hand ?? 0),
    quarantined: Number(r.units_quarantined ?? 0),
  }));

  return (
    <>
      <PageHeader
        title={me ? `Good ${new Date().getHours() < 12 ? "morning" : "afternoon"}, ${me.first_name}` : "Dashboard"}
        description="Live operational and compliance status across your sites."
      />

      {canReports && (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <KpiCard label="Units on hand" value={qty(s?.total_inventory_units, 0)} icon={Boxes} tone="brand" href="/inventory" loading={summary.isLoading} />
          <KpiCard label="Expiring ≤ 30 days" value={s?.expiring_soon_30_days} icon={AlarmClock} tone="warning" href="/batches?expiry=30" loading={summary.isLoading} />
          <KpiCard label="Quarantined batches" value={s?.quarantined_batches} icon={FlaskConical} tone="danger" href="/batches?quality_status=QUARANTINED" loading={summary.isLoading} />
          <KpiCard label="Expired with stock" value={s?.expired_batches} icon={PackageX} tone="danger" href="/batches?quality_status=EXPIRED" loading={summary.isLoading} />
          <KpiCard label="Open incidents" value={s?.open_compliance_incidents} icon={ShieldAlert} tone={s?.open_compliance_incidents ? "danger" : "success"} href="/compliance" loading={summary.isLoading} />
          <KpiCard label="Open excursions" value={s?.open_temperature_excursions} icon={Thermometer} tone={s?.open_temperature_excursions ? "danger" : "success"} href="/cold-chain" loading={summary.isLoading} />
          <KpiCard label="Pending approvals" value={s?.pending_approvals} icon={ClipboardCheck} tone="warning" href="/approvals" loading={summary.isLoading} />
          <KpiCard label="Open purchase orders" value={s?.open_purchase_orders} icon={ShoppingCart} href="/purchase-orders" hint={`${s?.active_suppliers ?? "-"} qualified suppliers`} loading={summary.isLoading} />
        </div>
      )}

      <div className="mt-6 grid gap-4 xl:grid-cols-2">
        {canReports && (
          <Card>
            <CardHeader>
              <CardTitle>Stock by time to expiry</CardTitle>
              <CardDescription>Units on hand, grouped by days remaining (FEFO risk).</CardDescription>
            </CardHeader>
            <CardContent className="h-64">
              {expiry.isLoading ? (
                <Skeleton className="h-full" />
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={buckets} margin={{ left: -10 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                    <XAxis dataKey="bucket" tick={{ fontSize: 12, fill: "var(--muted-foreground)" }} />
                    <YAxis tick={{ fontSize: 12, fill: "var(--muted-foreground)" }} />
                    <Tooltip contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8 }} />
                    <Bar dataKey="units" name="Units" radius={[4, 4, 0, 0]}>
                      {buckets.map((b) => (
                        <Cell key={b.key} fill={BUCKET_COLOR[b.key]} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              )}
            </CardContent>
          </Card>
        )}
        {canReports && (
          <Card>
            <CardHeader>
              <CardTitle>Stock by warehouse</CardTitle>
              <CardDescription>On hand vs. held in quarantine.</CardDescription>
            </CardHeader>
            <CardContent className="h-64">
              {warehouses.isLoading ? (
                <Skeleton className="h-full" />
              ) : whRows.length === 0 ? (
                <EmptyState title="No warehouses yet" icon={Truck} />
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={whRows} margin={{ left: -10 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                    <XAxis dataKey="code" tick={{ fontSize: 12, fill: "var(--muted-foreground)" }} />
                    <YAxis tick={{ fontSize: 12, fill: "var(--muted-foreground)" }} />
                    <Tooltip contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8 }} />
                    <Bar dataKey="onHand" name="On hand" stackId="a" fill="var(--primary)" />
                    <Bar dataKey="quarantined" name="Quarantined" stackId="a" fill="var(--destructive)" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </CardContent>
          </Card>
        )}

        {canTemp && (
          <Card>
            <CardHeader>
              <CardTitle>Open temperature excursions</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {excursions.data?.items.length ? (
                <ul className="divide-y">
                  {excursions.data.items.map((e) => (
                    <li key={e.id}>
                      <Link href={`/cold-chain?excursion=${e.id}`} className="flex items-center justify-between gap-3 px-5 py-3 hover:bg-muted/40">
                        <span>
                          <span className="font-medium tabular">{qty(e.observed_temperature)} °C</span>
                          <span className="ml-2 text-sm text-muted-foreground">
                            allowed {qty(e.allowed_minimum)}…{qty(e.allowed_maximum)} °C · {ago(e.started_at)}
                          </span>
                        </span>
                        <StatusBadge status={e.severity} />
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState title="Cold chain is within range" description="No open excursions." icon={Thermometer} />
              )}
            </CardContent>
          </Card>
        )}

        {canApprovals && (
          <Card>
            <CardHeader>
              <CardTitle>Waiting for your decision</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {pending.data?.items.length ? (
                <ul className="divide-y">
                  {pending.data.items.map((a) => (
                    <li key={a.id}>
                      <Link href="/approvals" className="flex items-center justify-between gap-3 px-5 py-3 hover:bg-muted/40">
                        <span>
                          <span className="font-medium">{humanize(a.request_type)}</span>
                          <span className="ml-2 text-sm text-muted-foreground">requested {ago(a.requested_at)}</span>
                        </span>
                        <StatusBadge status={a.status} />
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState title="Nothing to approve" description="Requests you can decide will appear here." icon={ClipboardCheck} />
              )}
            </CardContent>
          </Card>
        )}
      </div>
    </>
  );
}
