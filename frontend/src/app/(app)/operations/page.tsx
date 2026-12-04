"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, AlertOctagon, CheckCircle2, Clock, RotateCcw } from "lucide-react";
import { Fragment, Suspense, useMemo, useState } from "react";
import { toast } from "sonner";

import { KpiCard } from "@/components/app/kpi";
import { PageHeader } from "@/components/app/shell";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { FilterSelect } from "@/components/ui/filter-bar";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { clean, useUrlState } from "@/lib/hooks";
import { ago, dateTime, humanize, shortId } from "@/lib/utils";

const DEFAULTS = { page: "1", event_type: "" };

function seconds(s: number | null | undefined) {
  if (s == null) return "-";
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  return `${(s / 3600).toFixed(1)} h`;
}

function OperationsView() {
  const qc = useQueryClient();
  const [f, set] = useUrlState(DEFAULTS);
  const [open, setOpen] = useState<string | null>(null);

  const stats = useQuery({
    queryKey: ["ops", "stats"],
    queryFn: () => unwrap(api.GET("/api/v1/ops/outbox/stats")),
    refetchInterval: 10_000,
  });
  const dlq = useQuery({
    queryKey: ["ops", "dlq", f],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/ops/dlq", {
          params: {
            query: clean({
              page: Number(f.page),
              limit: 25,
              event_type: f.event_type,
              sort_by: "created_at",
              sort_order: "desc" as const,
            }),
          },
        }),
      ),
    refetchInterval: 15_000,
  });

  const eventTypes = useMemo(() => [...new Set(dlq.data?.items.map((e) => e.event_type) ?? [])].sort(), [dlq.data]);
  const refresh = () => void qc.invalidateQueries({ queryKey: ["ops"] });

  const replay = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.POST("/api/v1/ops/dlq/{event_id}/replay", {
          params: { path: { event_id: id } },
        }),
      ),
    onSuccess: (e) => {
      toast.success(`Re-queued ${e.event_type}`);
      refresh();
    },
  });
  const replayAll = useMutation({
    mutationFn: (eventType: string) =>
      unwrap(
        api.POST("/api/v1/ops/dlq/replay-all", {
          params: { query: { event_type: eventType } },
        }),
      ),
    onSuccess: (r) => {
      toast.success(`Re-queued ${String((r as Record<string, unknown>).replayed ?? "all")} events`);
      refresh();
    },
  });

  const by = stats.data?.by_status ?? {};
  const dead = (by.DEAD_LETTER ?? 0) + (by.FAILED ?? 0);

  return (
    <>
      <PageHeader title="Operations" description="Transactional outbox health and the dead-letter queue for failed integration events." />
      <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <KpiCard
          label="Pending"
          value={(by.PENDING ?? 0).toLocaleString()}
          icon={Clock}
          loading={stats.isLoading}
          tone={(by.PENDING ?? 0) > 100 ? "warning" : undefined}
        />
        <KpiCard
          label="Published"
          value={(by.PUBLISHED ?? by.PROCESSED ?? 0).toLocaleString()}
          icon={CheckCircle2}
          tone="success"
          loading={stats.isLoading}
        />
        <KpiCard
          label="Dead-lettered"
          value={dead.toLocaleString()}
          icon={AlertOctagon}
          tone={dead ? "danger" : undefined}
          loading={stats.isLoading}
        />
        <KpiCard
          label="Oldest pending"
          value={seconds(stats.data?.oldest_pending_seconds)}
          icon={Activity}
          tone={(stats.data?.oldest_pending_seconds ?? 0) > 300 ? "warning" : undefined}
          loading={stats.isLoading}
          hint="Relay lag"
        />
      </div>
      {stats.data && Object.keys(by).length > 0 && (
        <p className="mb-4 text-xs text-muted-foreground">
          {Object.entries(by)
            .map(([k, v]) => `${humanize(k)}: ${v}`)
            .join(" · ")}
        </p>
      )}

      <Card>
        <CardHeader className="flex-row flex-wrap items-start justify-between gap-2">
          <div>
            <CardTitle>Dead-letter queue</CardTitle>
            <CardDescription>Events that exhausted their retries. Replay after fixing the downstream cause.</CardDescription>
          </div>
          <div className="flex gap-2">
            <FilterSelect
              aria-label="Event type"
              className="sm:min-w-56"
              value={f.event_type}
              onChange={(e) => set({ event_type: e.target.value })}
            >
              <option value="">All event types</option>
              {eventTypes.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </FilterSelect>
            {f.event_type && (
              <Button variant="outline" loading={replayAll.isPending} onClick={() => replayAll.mutate(f.event_type)}>
                <RotateCcw /> Replay all
              </Button>
            )}
          </div>
        </CardHeader>
        <CardContent className="p-0">
          {dlq.isLoading ? (
            <TableSkeleton />
          ) : dlq.isError ? (
            <ErrorState error={dlq.error} onRetry={() => void dlq.refetch()} />
          ) : !dlq.data?.items.length ? (
            <EmptyState title="Dead-letter queue is empty" description="Every event was delivered." icon={CheckCircle2} />
          ) : (
            <>
              <Table>
                <THead>
                  <TR>
                    <TH>Event</TH>
                    <TH>Aggregate</TH>
                    <TH className="text-right">Attempts</TH>
                    <TH>Last error</TH>
                    <TH>Created</TH>
                    <TH />
                  </TR>
                </THead>
                <TBody>
                  {dlq.data.items.map((e) => (
                    <Fragment key={e.id}>
                      <TR className="cursor-pointer" onClick={() => setOpen(open === e.id ? null : e.id)}>
                        <TD>
                          <code className="rounded bg-muted px-1.5 py-0.5 text-xs">{e.event_type}</code>
                        </TD>
                        <TD className="text-xs">
                          {e.aggregate_type} <span className="font-mono text-muted-foreground">{shortId(e.aggregate_id)}</span>
                        </TD>
                        <TD className="text-right tabular">{e.attempts}</TD>
                        <TD className="max-w-80 truncate text-xs text-destructive" title={e.last_error ?? ""}>
                          {e.last_error ?? "-"}
                        </TD>
                        <TD title={dateTime(e.created_at)}>{ago(e.created_at)}</TD>
                        <TD className="text-right">
                          <Button
                            size="sm"
                            variant="outline"
                            loading={replay.isPending && replay.variables === e.id}
                            onClick={(ev) => {
                              ev.stopPropagation();
                              replay.mutate(e.id);
                            }}
                          >
                            <RotateCcw /> Replay
                          </Button>
                        </TD>
                      </TR>
                      {open === e.id && (
                        <tr>
                          <td colSpan={6} className="border-b bg-muted/40 p-4">
                            <pre className="max-h-72 overflow-auto font-mono text-xs">{JSON.stringify(e.payload, null, 2)}</pre>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </TBody>
              </Table>
              <Pagination
                page={dlq.data.page}
                limit={dlq.data.limit}
                totalPages={dlq.data.total_pages}
                total={dlq.data.total}
                onPage={(p) => set({ page: String(p) })}
              />
            </>
          )}
        </CardContent>
      </Card>
    </>
  );
}

export default function OperationsPage() {
  return (
    <Suspense>
      <OperationsView />
    </Suspense>
  );
}
