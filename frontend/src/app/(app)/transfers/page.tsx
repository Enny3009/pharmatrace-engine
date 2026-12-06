"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, PlayCircle, PackageCheck, X } from "lucide-react";
import Link from "next/link";
import { Suspense, useState } from "react";
import { toast } from "sonner";

import { ReasonDialog } from "@/components/app/dialogs";
import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { FilterSelect } from "@/components/ui/filter-bar";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/menus";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { useCan, useMe } from "@/lib/auth";
import { clean, useBatchesById, useLabels, useUrlState, useUserName } from "@/lib/hooks";
import { cn, dateTime, humanize, qty, shortId } from "@/lib/utils";
import { ProductCell } from "@/components/app/product-cell";

const DEFAULTS = { tab: "transfers", page: "1", status: "", highlight: "" };
type Pending =
  { kind: "transfer-approve" | "transfer-cancel"; id: string } | { kind: "adjustment-approve" | "adjustment-reject"; id: string };

function TransfersTable({
  status,
  page,
  highlight,
  onPage,
  onAction,
}: {
  status: string;
  page: number;
  highlight: string;
  onPage: (p: number) => void;
  onAction: (p: Pending) => void;
}) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const { product, locationLabel } = useLabels();
  const userName = useUserName();
  const canTransfer = useCan("inventory.transfer");
  const canApprove = useCan("inventory.transfer.approve");

  const list = useQuery({
    queryKey: ["transfers", "list", status, page],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/transfers", {
          params: { query: clean({ status, page, limit: 25 }) },
        }),
      ),
  });
  const batchNumbers = useBatchesById(list.data?.items.map((t) => t.batch_id) ?? []);
  const step = useMutation({
    mutationFn: ({ id, to }: { id: string; to: "start" | "complete" }) =>
      to === "start"
        ? unwrap(
            api.POST("/api/v1/transfers/{id}/start", {
              params: { path: { id } },
            }),
          )
        : unwrap(
            api.POST("/api/v1/transfers/{id}/complete", {
              params: { path: { id } },
            }),
          ),
    onSuccess: (t) => {
      toast.success(t.status === "COMPLETED" ? "Transfer completed: stock moved" : "Transfer in transit");
      void qc.invalidateQueries({ queryKey: ["transfers"] });
      void qc.invalidateQueries({ queryKey: ["inventory"] });
    },
  });

  if (list.isLoading) return <TableSkeleton />;
  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (!list.data?.items.length)
    return <EmptyState title="No transfers" description="Request a transfer from a row's menu on the Inventory page." />;

  return (
    <>
      <Table>
        <THead>
          <TR>
            <TH>Product and batch</TH>
            <TH>From → to</TH>
            <TH className="text-right">Qty</TH>
            <TH>Requested</TH>
            <TH>Status</TH>
            <TH />
          </TR>
        </THead>
        <TBody>
          {list.data.items.map((t) => {
            const mine = t.requested_by === me?.id;
            return (
              <TR key={t.id} className={cn(highlight === t.id && "bg-primary/5")}>
                <TD>
                  <ProductCell {...product(t.product_id)}>
                    <Link href={`/batches/${t.batch_id}`} className="mt-0.5 inline-block font-mono text-xs text-primary hover:underline">
                      Batch {batchNumbers.data?.[t.batch_id]?.batch_number ?? shortId(t.batch_id)}
                    </Link>
                  </ProductCell>
                </TD>
                <TD className="font-mono text-xs whitespace-nowrap">
                  <span className="block">{locationLabel(t.source_location_id)}</span>
                  <span className="block text-muted-foreground">→ {locationLabel(t.destination_location_id)}</span>
                </TD>
                <TD className="text-right tabular">{qty(t.quantity)}</TD>
                <TD className="whitespace-nowrap text-sm">
                  {userName(t.requested_by)}
                  <span className="block text-xs text-muted-foreground">{dateTime(t.created_at)}</span>
                </TD>
                <TD>
                  <StatusBadge status={t.status} />
                </TD>
                <TD className="text-right whitespace-nowrap">
                  {t.status === "PENDING" && mine && (
                    <span className="mr-1 text-xs text-muted-foreground">Waiting for another person to approve</span>
                  )}
                  {t.status === "PENDING" && canApprove && !mine && (
                    <Button size="sm" variant="outline" onClick={() => onAction({ kind: "transfer-approve", id: t.id })}>
                      <Check /> Approve
                    </Button>
                  )}
                  {t.status === "APPROVED" && canTransfer && (
                    <Button size="sm" variant="outline" onClick={() => step.mutate({ id: t.id, to: "start" })}>
                      <PlayCircle /> Start
                    </Button>
                  )}
                  {(t.status === "APPROVED" || t.status === "IN_TRANSIT") && canTransfer && (
                    <Button size="sm" className="ml-1" onClick={() => step.mutate({ id: t.id, to: "complete" })}>
                      <PackageCheck /> Complete
                    </Button>
                  )}
                  {(t.status === "PENDING" || t.status === "APPROVED") && canTransfer && (
                    <Button
                      size="sm"
                      variant="ghost"
                      aria-label="Cancel transfer"
                      onClick={() => onAction({ kind: "transfer-cancel", id: t.id })}
                    >
                      <X />
                    </Button>
                  )}
                </TD>
              </TR>
            );
          })}
        </TBody>
      </Table>
      <Pagination
        page={list.data.page}
        limit={list.data.limit}
        totalPages={list.data.total_pages}
        total={list.data.total}
        onPage={onPage}
      />
    </>
  );
}

function AdjustmentsTable({
  status,
  page,
  highlight,
  onPage,
  onAction,
}: {
  status: string;
  page: number;
  highlight: string;
  onPage: (p: number) => void;
  onAction: (p: Pending) => void;
}) {
  const { data: me } = useMe();
  const userName = useUserName();
  const { product, locationLabel } = useLabels();
  const canApprove = useCan("inventory.adjust.approve");
  const list = useQuery({
    queryKey: ["adjustments", "list", status, page],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/inventory/adjustments", {
          params: { query: clean({ status, page, limit: 25 }) },
        }),
      ),
  });

  const batchNumbers = useBatchesById(list.data?.items.flatMap((a) => (a.batch_id ? [a.batch_id] : [])) ?? []);

  if (list.isLoading) return <TableSkeleton />;
  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (!list.data?.items.length)
    return <EmptyState title="No adjustments" description="Record a cycle count from a row's menu on the Inventory page." />;

  return (
    <>
      <Table>
        <THead>
          <TR>
            <TH>Product, batch and location</TH>
            <TH className="text-right">System</TH>
            <TH className="text-right">Counted</TH>
            <TH className="text-right">Variance</TH>
            <TH>Reason</TH>
            <TH>Requested</TH>
            <TH>Status</TH>
            <TH />
          </TR>
        </THead>
        <TBody>
          {list.data.items.map((a) => {
            const diff = Number(a.difference);
            const mine = a.requested_by === me?.id;
            return (
              <TR key={a.id} className={cn(highlight === a.id && "bg-primary/5")}>
                <TD>
                  {a.product_id ? (
                    <ProductCell {...product(a.product_id)}>
                      <span className="mt-0.5 block font-mono text-xs text-muted-foreground">
                        {a.batch_id && (
                          <Link href={`/batches/${a.batch_id}`} className="text-primary hover:underline">
                            Batch {batchNumbers.data?.[a.batch_id]?.batch_number ?? "…"}
                          </Link>
                        )}
                        {a.storage_location_id && <> · {locationLabel(a.storage_location_id)}</>}
                      </span>
                    </ProductCell>
                  ) : (
                    <span className="font-mono text-xs">{shortId(a.inventory_id)}</span>
                  )}
                </TD>
                <TD className="text-right tabular">{qty(a.requested_quantity)}</TD>
                <TD className="text-right tabular">{qty(a.actual_quantity)}</TD>
                <TD className={cn("text-right tabular font-medium", diff < 0 ? "text-destructive" : diff > 0 && "text-success")}>
                  {diff > 0 ? "+" : ""}
                  {qty(diff)}
                </TD>
                <TD className="max-w-56 truncate text-sm" title={a.reason}>
                  {a.reason}
                </TD>
                <TD className="text-sm">
                  {userName(a.requested_by)}
                  <span className="block text-xs text-muted-foreground">{dateTime(a.created_at)}</span>
                </TD>
                <TD>
                  <StatusBadge status={a.status} />
                </TD>
                <TD className="text-right whitespace-nowrap">
                  {a.status === "PENDING" && mine && (
                    <span className="text-xs text-muted-foreground">Waiting for another person to approve</span>
                  )}
                  {a.status === "PENDING" && canApprove && !mine && (
                    <>
                      <Button size="sm" variant="outline" onClick={() => onAction({ kind: "adjustment-approve", id: a.id })}>
                        <Check /> Approve
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label="Reject adjustment"
                        onClick={() => onAction({ kind: "adjustment-reject", id: a.id })}
                      >
                        <X />
                      </Button>
                    </>
                  )}
                </TD>
              </TR>
            );
          })}
        </TBody>
      </Table>
      <Pagination
        page={list.data.page}
        limit={list.data.limit}
        totalPages={list.data.total_pages}
        total={list.data.total}
        onPage={onPage}
      />
    </>
  );
}

const COPY: Record<
  Pending["kind"],
  {
    title: string;
    label: string;
    optional?: boolean;
    destructive?: boolean;
    confirm: string;
  }
> = {
  "transfer-approve": {
    title: "Approve transfer",
    label: "Comments",
    optional: true,
    confirm: "Approve",
  },
  "transfer-cancel": {
    title: "Cancel transfer",
    label: "Reason",
    destructive: true,
    confirm: "Cancel transfer",
  },
  "adjustment-approve": {
    title: "Approve adjustment",
    label: "Comments",
    optional: true,
    confirm: "Approve and apply",
  },
  "adjustment-reject": {
    title: "Reject adjustment",
    label: "Comments",
    destructive: true,
    confirm: "Reject",
  },
};

function TransfersView() {
  const qc = useQueryClient();
  const [f, set] = useUrlState(DEFAULTS);
  const [pending, setPending] = useState<Pending | null>(null);

  async function confirm(p: Pending, text: string) {
    const path = { params: { path: { id: p.id } } };
    if (p.kind === "transfer-approve")
      await unwrap(
        api.POST("/api/v1/transfers/{id}/approve", {
          ...path,
          body: { comments: text || null },
        }),
      );
    if (p.kind === "transfer-cancel")
      await unwrap(
        api.POST("/api/v1/transfers/{id}/cancel", {
          ...path,
          body: { reason: text },
        }),
      );
    if (p.kind === "adjustment-approve")
      await unwrap(
        api.POST("/api/v1/inventory/adjustments/{id}/approve", {
          ...path,
          body: { comments: text || null },
        }),
      );
    if (p.kind === "adjustment-reject")
      await unwrap(
        api.POST("/api/v1/inventory/adjustments/{id}/reject", {
          ...path,
          body: { comments: text },
        }),
      );
    toast.success(`${COPY[p.kind].title}: done`);
    for (const k of ["transfers", "adjustments", "inventory", "approvals"]) void qc.invalidateQueries({ queryKey: [k] });
  }

  const statuses =
    f.tab === "transfers"
      ? ["PENDING", "APPROVED", "IN_TRANSIT", "COMPLETED", "CANCELLED"]
      : ["PENDING", "APPROVED", "REJECTED", "COMPLETED"];
  const cfg = pending ? COPY[pending.kind] : null;

  return (
    <>
      <PageHeader
        title="Transfers & counts"
        description="Stock moves between locations and corrections from stock counts. Each needs approval from a second person."
      />
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
          <Tabs value={f.tab} onValueChange={(v) => set({ tab: v, status: "" })}>
            <TabsList>
              <TabsTrigger value="transfers">Transfers</TabsTrigger>
              <TabsTrigger value="adjustments">Count adjustments</TabsTrigger>
            </TabsList>
          </Tabs>
          <FilterSelect aria-label="Status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
            <option value="">Any status</option>
            {statuses.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </FilterSelect>
        </CardHeader>
        <CardContent className="p-0">
          {f.tab === "transfers" ? (
            <TransfersTable
              status={f.status}
              page={Number(f.page)}
              highlight={f.highlight}
              onPage={(p) => set({ page: String(p) })}
              onAction={setPending}
            />
          ) : (
            <AdjustmentsTable
              status={f.status}
              page={Number(f.page)}
              highlight={f.highlight}
              onPage={(p) => set({ page: String(p) })}
              onAction={setPending}
            />
          )}
        </CardContent>
      </Card>
      {pending && cfg && (
        <ReasonDialog
          open
          onOpenChange={(o) => !o && setPending(null)}
          title={cfg.title}
          label={cfg.label}
          optional={cfg.optional}
          destructive={cfg.destructive}
          confirmLabel={cfg.confirm}
          onConfirm={(t) => confirm(pending, t)}
        />
      )}
    </>
  );
}

export default function TransfersPage() {
  return (
    <Suspense>
      <TransfersView />
    </Suspense>
  );
}
