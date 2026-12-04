"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BellOff, CheckCheck } from "lucide-react";
import { Suspense } from "react";

import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { FilterBar, FilterSelect } from "@/components/ui/filter-bar";
import { EmptyState, ErrorState, Pagination, TableSkeleton } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { clean, useUrlState } from "@/lib/hooks";
import { ago, cn, dateTime, humanize } from "@/lib/utils";

const DEFAULTS = { page: "1", unread: "", severity: "" };

function NotificationsView() {
  const qc = useQueryClient();
  const [f, set, { isFiltered, reset }] = useUrlState(DEFAULTS);
  const list = useQuery({
    queryKey: ["notifications", "list", f],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/notifications", {
          params: {
            query: clean({
              page: Number(f.page),
              limit: 25,
              unread_only: f.unread === "true" || undefined,
              severity: f.severity,
              sort_by: "created_at",
              sort_order: "desc" as const,
            }),
          },
        }),
      ),
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["notifications"] });
  const markRead = useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.POST("/api/v1/notifications/{notification_id}/read", {
          params: { path: { notification_id: id } },
        }),
      ),
    onSuccess: refresh,
  });
  const markAll = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/notifications/read-all")),
    onSuccess: refresh,
  });

  return (
    <>
      <PageHeader
        title="Notifications"
        description="Alerts for you. Critical alerts are also sent by email or text message when those are set up."
        actions={
          <Button variant="outline" onClick={() => markAll.mutate()} loading={markAll.isPending}>
            <CheckCheck /> Mark all read
          </Button>
        }
      />
      <Card>
        <CardHeader>
          <FilterBar isFiltered={isFiltered} onClear={reset}>
            <FilterSelect aria-label="Read state" value={f.unread} onChange={(e) => set({ unread: e.target.value })}>
              <option value="">Read and unread</option>
              <option value="true">Unread only</option>
            </FilterSelect>
            <FilterSelect aria-label="Severity" value={f.severity} onChange={(e) => set({ severity: e.target.value })}>
              <option value="">Any severity</option>
              {["INFO", "WARNING", "CRITICAL"].map((s) => (
                <option key={s} value={s}>
                  {humanize(s)}
                </option>
              ))}
            </FilterSelect>
          </FilterBar>
        </CardHeader>
        <CardContent className="p-0">
          {list.isLoading ? (
            <TableSkeleton cols={3} />
          ) : list.isError ? (
            <ErrorState error={list.error} onRetry={() => void list.refetch()} />
          ) : !list.data?.items.length ? (
            <EmptyState title="You're all caught up" icon={BellOff} />
          ) : (
            <>
              <ul className="divide-y">
                {list.data.items.map((n) => (
                  <li key={n.id} className={cn("flex gap-4 px-5 py-4", !n.read_at && "bg-primary/[0.03]")}>
                    <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", n.read_at ? "bg-transparent" : "bg-primary")} aria-hidden />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className={cn("text-sm", !n.read_at && "font-semibold")}>{n.title}</span>
                        <StatusBadge status={n.severity} />
                        <span className="text-xs text-muted-foreground">{humanize(n.type)}</span>
                      </div>
                      <p className="mt-1 whitespace-pre-wrap text-sm text-muted-foreground">{n.message}</p>
                      <p className="mt-1 text-xs text-muted-foreground" title={dateTime(n.created_at)}>
                        {ago(n.created_at)}
                      </p>
                    </div>
                    {!n.read_at && (
                      <Button size="sm" variant="ghost" onClick={() => markRead.mutate(n.id)}>
                        Mark read
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
              <Pagination
                page={list.data.page}
                limit={list.data.limit}
                totalPages={list.data.total_pages}
                total={list.data.total}
                onPage={(p) => set({ page: String(p) })}
              />
            </>
          )}
        </CardContent>
      </Card>
    </>
  );
}

export default function NotificationsPage() {
  return (
    <Suspense>
      <NotificationsView />
    </Suspense>
  );
}
