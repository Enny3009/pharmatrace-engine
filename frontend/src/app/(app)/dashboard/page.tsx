"use client";

import { useQuery } from "@tanstack/react-query";
import {
  AlarmClock,
  ArrowRight,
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
import type * as React from "react";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { AXIS_TICK, TOOLTIP_STYLE } from "@/components/app/chart";
import { KpiCard, KpiGroup, type KpiTone } from "@/components/app/kpi";
import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, Skeleton } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { useCan, useMe } from "@/lib/auth";
import { useLabels } from "@/lib/hooks";
import { ago, humanize, qty } from "@/lib/utils";

const BUCKETS: { key: string; label: string; short: string; color: string }[] = [
  // One hue for stock that can still be used; red is kept for the one bucket that is a problem.
  { key: "EXPIRED", label: "Expired", short: "Expired", color: "var(--chart-critical)" },
  { key: "0-7_DAYS", label: "0–7 days", short: "0–7d", color: "var(--chart-1)" },
  { key: "8-30_DAYS", label: "8–30 days", short: "8–30d", color: "var(--chart-1)" },
  { key: "31-60_DAYS", label: "31–60 days", short: "31–60d", color: "var(--chart-1)" },
  { key: "61-90_DAYS", label: "61–90 days", short: "61–90d", color: "var(--chart-1)" },
  { key: ">90_DAYS", label: "Over 90 days", short: "90d+", color: "var(--chart-1)" },
];

/** Zero is good news for problem counts, so it shows as neutral instead of alarming. */
function alertTone(n: number | undefined, tone: KpiTone): KpiTone {
  return n ? tone : "neutral";
}

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

function ViewAll({ href, children = "View all" }: { href: string; children?: React.ReactNode }) {
  return (
    <Link href={href} className="inline-flex shrink-0 items-center gap-1 text-sm text-primary hover:underline">
      {children} <ArrowRight className="size-3.5" />
    </Link>
  );
}

export default function DashboardPage() {
  const { data: me } = useMe();
  const canReports = useCan("report.read");
  const canTemp = useCan("temperature.read");
  const canApprovals = useCan("approval.read");
  const { locationLabel } = useLabels();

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
    queryFn: () => unwrap(api.GET("/api/v1/temperature/excursions", { params: { query: { status: "OPEN,INVESTIGATING", limit: 5 } } })),
    enabled: canTemp,
    refetchInterval: 30_000,
  });
  const pending = useQuery({
    queryKey: ["approvals", "pending", "dashboard"],
    queryFn: () => unwrap(api.GET("/api/v1/approvals/pending", { params: { query: { limit: 5 } } })),
    enabled: canApprovals,
  });

  const s = summary.data;
  const loading = summary.isLoading;
  const buckets = BUCKETS.map((b) => ({
    ...b,
    units: (expiry.data?.rows ?? []).filter((r) => r.expiry_bucket === b.key).reduce((sum, r) => sum + Number(r.quantity_on_hand ?? 0), 0),
  }));
  const whRows = (warehouses.data?.rows ?? []).map((r) => ({
    code: String(r.code),
    onHand: Number(r.units_on_hand ?? 0),
    quarantined: Number(r.units_quarantined ?? 0),
  }));

  return (
    <>
      <PageHeader
        title={me ? `${greeting()}, ${me.first_name}` : "Dashboard"}
        description="What needs attention across your sites today."
      />

      {canReports && (
        <div className="space-y-5">
          <KpiGroup title="Stock and batches">
            <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
              <KpiCard
                label="Units on hand"
                value={qty(s?.total_inventory_units, 0)}
                icon={Boxes}
                tone="brand"
                href="/inventory"
                loading={loading}
              />
              <KpiCard
                label="Expiring within 30 days"
                value={s?.expiring_soon_30_days}
                icon={AlarmClock}
                tone={alertTone(s?.expiring_soon_30_days, "warning")}
                href="/batches?expiry=30"
                loading={loading}
              />
              <KpiCard
                label="Expired, still in stock"
                value={s?.expired_batches}
                icon={PackageX}
                tone={alertTone(s?.expired_batches, "danger")}
                href="/batches?quality_status=EXPIRED"
                loading={loading}
              />
              <KpiCard
                label="In quarantine"
                value={s?.quarantined_batches}
                icon={FlaskConical}
                tone={alertTone(s?.quarantined_batches, "warning")}
                href="/batches?quality_status=QUARANTINED"
                loading={loading}
              />
            </div>
          </KpiGroup>

          <div className="grid gap-5 xl:grid-cols-5">
            <KpiGroup title="Quality and cold chain" className="xl:col-span-3">
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                <KpiCard
                  label="Open incidents"
                  value={s?.open_compliance_incidents}
                  icon={ShieldAlert}
                  tone={alertTone(s?.open_compliance_incidents, "danger")}
                  href="/compliance?status=OPEN,ASSIGNED"
                  loading={loading}
                />
                <KpiCard
                  label="Open excursions"
                  value={s?.open_temperature_excursions}
                  icon={Thermometer}
                  tone={alertTone(s?.open_temperature_excursions, "danger")}
                  href="/cold-chain?status=OPEN,INVESTIGATING"
                  loading={loading}
                />
                <KpiCard
                  label="Approvals waiting"
                  value={s?.pending_approvals}
                  icon={ClipboardCheck}
                  tone={alertTone(s?.pending_approvals, "warning")}
                  href="/approvals"
                  loading={loading}
                />
              </div>
            </KpiGroup>
            <KpiGroup title="Procurement" className="xl:col-span-2">
              <div className="grid grid-cols-2 gap-3">
                <KpiCard
                  label="Open purchase orders"
                  value={s?.open_purchase_orders}
                  icon={ShoppingCart}
                  href="/purchase-orders"
                  loading={loading}
                />
                <KpiCard label="Approved suppliers" value={s?.active_suppliers} icon={Truck} href="/suppliers" loading={loading} />
              </div>
            </KpiGroup>
          </div>
        </div>
      )}

      <div className="mt-6 grid gap-4 xl:grid-cols-2">
        {canReports && (
          <Card>
            <CardHeader>
              <CardTitle>Stock by time to expiry</CardTitle>
              <CardDescription>Units on hand, grouped by how long until they expire.</CardDescription>
            </CardHeader>
            <CardContent className="h-64">
              {expiry.isLoading ? (
                <Skeleton className="h-full" />
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={buckets} margin={{ top: 16, left: 0, right: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                    <XAxis dataKey="short" tick={AXIS_TICK} interval={0} />
                    <YAxis tick={AXIS_TICK} tickFormatter={(v: number) => v.toLocaleString()} width={56} />
                    <Tooltip
                      contentStyle={TOOLTIP_STYLE}
                      cursor={{ fill: "var(--muted)" }}
                      formatter={(v) => Number(v).toLocaleString()}
                      labelFormatter={(s) => BUCKETS.find((b) => b.short === s)?.label ?? String(s)}
                    />
                    <Bar dataKey="units" name="Units" radius={[4, 4, 0, 0]} maxBarSize={56}>
                      {buckets.map((b) => (
                        <Cell key={b.key} fill={b.color} />
                      ))}
                      <LabelList
                        dataKey="units"
                        position="top"
                        fontSize={11}
                        fill="var(--muted-foreground)"
                        formatter={(v: unknown) => (Number(v) ? Number(v).toLocaleString() : "")}
                      />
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
              <CardDescription>Units on hand at each site, with the share held in quarantine.</CardDescription>
            </CardHeader>
            <CardContent className="h-64">
              {warehouses.isLoading ? (
                <Skeleton className="h-full" />
              ) : whRows.length === 0 ? (
                <EmptyState title="No warehouses yet" icon={Truck} />
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={whRows} margin={{ left: 0, right: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                    <XAxis dataKey="code" tick={AXIS_TICK} />
                    <YAxis tick={AXIS_TICK} tickFormatter={(v: number) => v.toLocaleString()} width={56} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} cursor={{ fill: "var(--muted)" }} formatter={(v) => Number(v).toLocaleString()} />
                    <Legend
                      iconType="circle"
                      iconSize={8}
                      wrapperStyle={{ fontSize: 12 }}
                      formatter={(v: string) => <span className="text-muted-foreground">{v}</span>}
                    />
                    <Bar
                      dataKey="onHand"
                      name="On hand"
                      stackId="a"
                      fill="var(--chart-1)"
                      stroke="var(--card)"
                      strokeWidth={2}
                      maxBarSize={72}
                    />
                    <Bar
                      dataKey="quarantined"
                      name="Quarantined"
                      stackId="a"
                      fill="var(--chart-2)"
                      stroke="var(--card)"
                      strokeWidth={2}
                      radius={[4, 4, 0, 0]}
                      maxBarSize={72}
                    />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </CardContent>
          </Card>
        )}

        {canTemp && (
          <Card>
            <CardHeader className="flex-row items-start justify-between gap-3">
              <div>
                <CardTitle>Open temperature excursions</CardTitle>
                <CardDescription>Storage locations currently outside their allowed range.</CardDescription>
              </div>
              <ViewAll href="/cold-chain?status=OPEN,INVESTIGATING" />
            </CardHeader>
            <CardContent className="p-0">
              {excursions.data?.items.length ? (
                <ul className="divide-y">
                  {excursions.data.items.map((e) => (
                    <li key={e.id}>
                      <Link
                        href="/cold-chain?status=OPEN,INVESTIGATING"
                        className="flex items-center justify-between gap-3 px-5 py-3 hover:bg-muted/40"
                      >
                        <span className="min-w-0">
                          <span className="block font-medium">{locationLabel(e.storage_location_id)}</span>
                          <span className="block text-sm text-muted-foreground">
                            <span className="tabular">{qty(e.observed_temperature)} °C</span> (allowed {qty(e.allowed_minimum)} to{" "}
                            {qty(e.allowed_maximum)} °C), started {ago(e.started_at)}
                          </span>
                        </span>
                        <StatusBadge status={e.severity} />
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <EmptyState title="Every location is within range" description="No open temperature excursions." icon={Thermometer} />
              )}
            </CardContent>
          </Card>
        )}

        {canApprovals && (
          <Card>
            <CardHeader className="flex-row items-start justify-between gap-3">
              <div>
                <CardTitle>Waiting for your decision</CardTitle>
                <CardDescription>Requests you are allowed to approve or reject.</CardDescription>
              </div>
              <ViewAll href="/approvals" />
            </CardHeader>
            <CardContent className="p-0">
              {pending.data?.items.length ? (
                <ul className="divide-y">
                  {pending.data.items.map((a) => (
                    <li key={a.id}>
                      <Link href="/approvals" className="flex items-center justify-between gap-3 px-5 py-3 hover:bg-muted/40">
                        <span className="min-w-0">
                          <span className="block font-medium">{humanize(a.request_type)}</span>
                          <span className="block text-sm text-muted-foreground">Requested {ago(a.requested_at)}</span>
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
