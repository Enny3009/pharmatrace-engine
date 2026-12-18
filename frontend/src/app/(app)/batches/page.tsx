"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Suspense, useMemo } from "react";
import { addDays, format } from "date-fns";

import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { clean, useLabels, useProducts, useUrlState } from "@/lib/hooks";
import { date, daysUntil, humanize, qty } from "@/lib/utils";
import { FilterBar, FilterSelect, SearchInput } from "@/components/ui/filter-bar";
import { ProductCell } from "@/components/app/product-cell";

const DEFAULTS = { page: "1", quality_status: "", release_status: "", product_id: "", batch_number: "", expiry: "" };

function BatchesView() {
  const [f, set, { isFiltered, reset }] = useUrlState(DEFAULTS);
  const products = useProducts();
  const { product } = useLabels();
  // "Expires within N days" = from today up to today + N. Already-expired lots have their own
  // quality-status filter ("Expired"), so they are not mixed in here.
  const [expiryAfter, expiryBefore] = useMemo(
    () => (f.expiry ? [format(new Date(), "yyyy-MM-dd"), format(addDays(new Date(), Number(f.expiry)), "yyyy-MM-dd")] : ["", ""]),
    [f.expiry],
  );

  const list = useQuery({
    queryKey: ["batches", "list", f],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/batches", {
          params: {
            query: clean({
              page: Number(f.page),
              limit: 25,
              quality_status: f.quality_status,
              release_status: f.release_status,
              product_id: f.product_id,
              batch_number: f.batch_number,
              expiry_after: expiryAfter,
              expiry_before: expiryBefore,
              sort_by: f.expiry ? "expiry_date" : "created_at",
              sort_order: (f.expiry ? "asc" : "desc") as "asc" | "desc",
            }),
          },
        }),
      ),
  });

  return (
    <>
      <PageHeader title="Batches" description="Every batch received, with its expiry date, quality status and release decision." />
      <Card>
        <CardHeader>
          <FilterBar isFiltered={isFiltered} onClear={reset}>
            <SearchInput
              label="Search batch number"
              placeholder="Batch number…"
              value={f.batch_number}
              onSearch={(v) => set({ batch_number: v })}
            />
            <FilterSelect aria-label="Product" value={f.product_id} onChange={(e) => set({ product_id: e.target.value })}>
              <option value="">All products</option>
              {products.data?.items.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.sku}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect aria-label="Quality status" value={f.quality_status} onChange={(e) => set({ quality_status: e.target.value })}>
              <option value="">Any quality status</option>
              {["PENDING", "APPROVED", "QUARANTINED", "REJECTED", "RECALLED", "EXPIRED"].map((s) => (
                <option key={s} value={s}>
                  {humanize(s)}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect aria-label="Release status" value={f.release_status} onChange={(e) => set({ release_status: e.target.value })}>
              <option value="">Any release status</option>
              <option value="RELEASED">Released</option>
              <option value="UNRELEASED">Unreleased</option>
            </FilterSelect>
            <FilterSelect aria-label="Expiry window" value={f.expiry} onChange={(e) => set({ expiry: e.target.value })}>
              <option value="">Any expiry</option>
              <option value="7">Expires within 7 days</option>
              <option value="30">Expires within 30 days</option>
              <option value="90">Expires within 90 days</option>
            </FilterSelect>
          </FilterBar>
        </CardHeader>
        <CardContent className="p-0">
          {list.isLoading ? (
            <TableSkeleton />
          ) : list.isError ? (
            <ErrorState error={list.error} onRetry={() => void list.refetch()} />
          ) : !list.data?.items.length ? (
            <EmptyState title="No batches found" description="Batches are created when QA accepts an inspected goods receipt." />
          ) : (
            <>
              <Table>
                <THead>
                  <TR>
                    <TH>Batch</TH>
                    <TH>Product</TH>
                    <TH>Expiry</TH>
                    <TH>Quality</TH>
                    <TH>Release</TH>
                    <TH className="text-right">Received</TH>
                    <TH className="text-right">Available</TH>
                    <TH className="text-right">Held</TH>
                  </TR>
                </THead>
                <TBody>
                  {list.data.items.map((b) => {
                    const days = daysUntil(b.expiry_date);
                    return (
                      <TR key={b.id}>
                        <TD>
                          <Link href={`/batches/${b.id}`} className="font-mono text-sm font-medium text-primary hover:underline">
                            {b.batch_number}
                          </Link>
                          <span className="block whitespace-nowrap font-mono text-xs text-muted-foreground">{b.lot_number}</span>
                        </TD>
                        <TD>
                          <ProductCell {...product(b.product_id)} />
                        </TD>
                        <TD className="whitespace-nowrap">
                          {date(b.expiry_date)}
                          <span className={days <= 30 ? "ml-1 text-xs font-medium text-destructive" : "ml-1 text-xs text-muted-foreground"}>
                            {days < 0 ? "expired" : `${days} d`}
                          </span>
                        </TD>
                        <TD>
                          <StatusBadge status={b.quality_status} />
                        </TD>
                        <TD>
                          <StatusBadge status={b.release_status} />
                        </TD>
                        <TD className="text-right tabular">{qty(b.quantity_received)}</TD>
                        <TD className="text-right tabular">{qty(b.quantity_available)}</TD>
                        <TD className="text-right tabular text-muted-foreground">
                          {Number(b.quantity_quarantined) ? qty(b.quantity_quarantined) : "-"}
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
                onPage={(p) => set({ page: String(p) })}
              />
            </>
          )}
        </CardContent>
      </Card>
    </>
  );
}

export default function BatchesPage() {
  return (
    <Suspense>
      <BatchesView />
    </Suspense>
  );
}
