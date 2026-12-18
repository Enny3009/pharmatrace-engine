"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Suspense } from "react";

import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { clean, useUrlState, useWarehouses } from "@/lib/hooks";
import { dateTime, humanize, qty } from "@/lib/utils";
import { FilterBar, FilterSelect } from "@/components/ui/filter-bar";

const DEFAULTS = { page: "1", status: "", warehouse_id: "" };

function ReceivingView() {
  const [f, set, { isFiltered, reset }] = useUrlState(DEFAULTS);
  const warehouses = useWarehouses("all");
  const whCode = (id: string) => warehouses.data?.items.find((w) => w.id === id)?.code ?? id.slice(0, 8);

  const list = useQuery({
    queryKey: ["receipts", "list", f],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/goods-receipts", {
          params: {
            query: clean({
              page: Number(f.page),
              limit: 25,
              status_filter: f.status,
              warehouse_id: f.warehouse_id,
              sort_by: "received_at",
              sort_order: "desc" as const,
            }),
          },
        }),
      ),
  });

  return (
    <>
      <PageHeader
        title="Receiving"
        description="Deliveries received against approved purchase orders. Record a delivery from its purchase order; QA inspects and accepts it here."
      />
      <Card>
        <CardHeader>
          <FilterBar isFiltered={isFiltered} onClear={reset}>
          <FilterSelect aria-label="Status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
            <option value="">All statuses</option>
            {["PENDING", "INSPECTED", "ACCEPTED", "PARTIALLY_ACCEPTED", "REJECTED"].map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </FilterSelect>
          <FilterSelect aria-label="Warehouse" value={f.warehouse_id} onChange={(e) => set({ warehouse_id: e.target.value })}>
            <option value="">All warehouses</option>
            {warehouses.data?.items.map((w) => (
              <option key={w.id} value={w.id}>
                {w.code} · {w.name}
              </option>
            ))}
          </FilterSelect>
          </FilterBar>
        </CardHeader>
        <CardContent className="p-0">
          {list.isLoading ? (
            <TableSkeleton />
          ) : list.isError ? (
            <ErrorState error={list.error} onRetry={() => void list.refetch()} />
          ) : !list.data?.items.length ? (
            <EmptyState title="No goods receipts" description="Open an approved purchase order and choose “Receive goods”." />
          ) : (
            <>
              <Table>
                <THead>
                  <TR>
                    <TH>Receipt</TH>
                    <TH>Warehouse</TH>
                    <TH>Status</TH>
                    <TH>Received</TH>
                    <TH className="text-right">Units received</TH>
                    <TH className="text-right">Accepted</TH>
                  </TR>
                </THead>
                <TBody>
                  {list.data.items.map((r) => (
                    <TR key={r.id}>
                      <TD>
                        <Link href={`/receiving/${r.id}`} className="font-mono text-sm font-medium text-primary hover:underline">
                          {r.receipt_number}
                        </Link>
                      </TD>
                      <TD className="font-mono text-xs">{whCode(r.warehouse_id)}</TD>
                      <TD>
                        <StatusBadge status={r.status} />
                      </TD>
                      <TD>{dateTime(r.received_at)}</TD>
                      <TD className="text-right tabular">{qty(r.items.reduce((s, i) => s + Number(i.quantity_received), 0))}</TD>
                      <TD className="text-right tabular">{qty(r.items.reduce((s, i) => s + Number(i.quantity_accepted), 0))}</TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
              <Pagination page={list.data.page} limit={list.data.limit} totalPages={list.data.total_pages} total={list.data.total} onPage={(p) => set({ page: String(p) })} />
            </>
          )}
        </CardContent>
      </Card>
    </>
  );
}

export default function ReceivingPage() {
  return (
    <Suspense>
      <ReceivingView />
    </Suspense>
  );
}
