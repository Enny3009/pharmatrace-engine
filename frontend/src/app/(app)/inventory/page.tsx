"use client";

import { useQuery } from "@tanstack/react-query";
import {
  ArrowRightLeft,
  Boxes,
  FlaskConical,
  History,
  MoreHorizontal,
  PackageCheck,
  PackageMinus,
  Route,
  Scale,
  Trash2,
  TrendingDown,
} from "lucide-react";
import { Suspense, useMemo, useState } from "react";

import { KpiCard } from "@/components/app/kpi";
import { PageHeader } from "@/components/app/shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/form-controls";
import { FilterBar, FilterSelect } from "@/components/ui/filter-bar";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/menus";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { Can, useCan } from "@/lib/auth";
import { clean, useLabels, useProducts, useUrlState, useWarehouses } from "@/lib/hooks";
import { date, daysUntil, humanize, qty } from "@/lib/utils";

import { CountDialog, IssueDialog, MovementsDialog, TransferDialog, WriteOffDialog } from "./stock-dialogs";
import { ProductCell } from "@/components/app/product-cell";

type Inventory = Schemas["InventoryRead"];
type Action = "issue" | "count" | "writeoff" | "history" | "transfer";

const DEFAULTS = {
  page: "1",
  warehouse_id: "",
  product_id: "",
  batch_status: "",
  low_stock: "",
};

function FefoTool() {
  const products = useProducts();
  const [productId, setProductId] = useState("");
  const [quantity, setQuantity] = useState("");
  const [open, setOpen] = useState(false);
  const fefo = useQuery({
    queryKey: ["fefo", productId, quantity],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/inventory/fefo-recommendation", {
          params: { query: { product_id: productId, quantity } },
        }),
      ),
    enabled: open && !!productId && Number(quantity) > 0,
  });

  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        <Route /> FEFO allocation
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent wide confirmDiscard={false}>
          <DialogHeader>
            <DialogTitle>First-expiry, first-out allocation</DialogTitle>
            <DialogDescription>
              Shows which released, in-date lots to pick first (nearest expiry first). It is a picking plan: nothing is issued here. Issue
              each lot with <strong>Issue stock</strong> in its row&apos;s ⋯ menu.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-[1fr_10rem]">
            <Field required label="Product" htmlFor="fefo-product">
              <Select id="fefo-product" value={productId} onChange={(e) => setProductId(e.target.value)}>
                <option value="">Select a product…</option>
                {products.data?.items.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.sku} · {p.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field required label="Quantity needed" htmlFor="fefo-qty">
              <Input id="fefo-qty" type="number" min="1" value={quantity} onChange={(e) => setQuantity(e.target.value)} />
            </Field>
          </div>
          {fefo.data && (
            <div className="rounded-lg border">
              <div className="flex items-center justify-between border-b px-4 py-2 text-sm">
                <span>
                  Allocated <strong className="tabular">{qty(fefo.data.total_allocated)}</strong> of {qty(fefo.data.requested_quantity)}
                </span>
                <Badge tone={fefo.data.fully_allocated ? "success" : "warning"}>
                  {fefo.data.fully_allocated ? "Fully covered" : "Shortfall"}
                </Badge>
              </div>
              {fefo.data.allocations.length === 0 ? (
                <EmptyState title="No issuable stock" description="Nothing released and in date for this product." />
              ) : (
                <Table>
                  <THead>
                    <TR>
                      <TH>#</TH>
                      <TH>Batch / lot</TH>
                      <TH>Expiry</TH>
                      <TH>Location</TH>
                      <TH className="text-right">Take</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {fefo.data.allocations.map((a, i) => (
                      <TR key={a.inventory_id}>
                        <TD>{i + 1}</TD>
                        <TD>
                          <span className="font-medium">{a.batch_number}</span>
                          <span className="ml-1 text-xs text-muted-foreground">{a.lot_number}</span>
                        </TD>
                        <TD>
                          {date(a.expiry_date)} <span className="text-xs text-muted-foreground">({daysUntil(a.expiry_date)} d)</span>
                        </TD>
                        <TD className="font-mono text-xs">{a.storage_location_code}</TD>
                        <TD className="text-right font-semibold tabular">{qty(a.allocated_quantity)}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              )}
            </div>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>
              Done
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function InventoryView() {
  const [filters, setFilters, { isFiltered, reset }] = useUrlState(DEFAULTS);
  const warehouses = useWarehouses();
  const products = useProducts();
  const { productLabel, product, locationLabel } = useLabels();
  const [active, setActive] = useState<{
    action: Action;
    row: Inventory;
  } | null>(null);
  const canIssue = useCan("inventory.issue");

  const summary = useQuery({
    queryKey: ["inventory", "summary"],
    queryFn: () => unwrap(api.GET("/api/v1/inventory/summary")),
  });
  const list = useQuery({
    queryKey: ["inventory", "list", filters],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/inventory", {
          params: {
            query: clean({
              page: Number(filters.page),
              limit: 25,
              warehouse_id: filters.warehouse_id,
              product_id: filters.product_id,
              batch_status: filters.batch_status,
              low_stock: filters.low_stock === "true" ? true : undefined,
              sort_by: "expiry_date",
              sort_order: "asc" as const,
            }),
          },
        }),
      ),
  });

  // Batch metadata (number, expiry, status) for the rows on this page.
  const batchIds = useMemo(() => [...new Set(list.data?.items.map((r) => r.batch_id) ?? [])], [list.data]);
  const batches = useQuery({
    queryKey: ["batches", "byIds", batchIds],
    queryFn: async () => {
      const results = await Promise.all(
        batchIds.map((id) => unwrap(api.GET("/api/v1/batches/{id}", { params: { path: { id } } })).catch(() => null)),
      );
      return Object.fromEntries(results.filter(Boolean).map((b) => [b!.id, b!]));
    },
    enabled: batchIds.length > 0,
  });

  const s = summary.data;
  const label = (r: Inventory | null) => (r ? `${productLabel(r.product_id)} @ ${locationLabel(r.storage_location_id)}` : "");
  const close = () => setActive(null);

  return (
    <>
      <PageHeader
        title="Inventory"
        description="Stock by batch and storage location. Every change is recorded as a stock movement in the audit trail."
        actions={<FefoTool />}
      />

      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <KpiCard label="Units on hand" value={qty(s?.total_units_on_hand, 0)} icon={Boxes} tone="brand" loading={summary.isLoading} />
        <KpiCard
          label="Available to use"
          value={qty(s?.total_units_available, 0)}
          icon={PackageCheck}
          tone="success"
          hint="QC approved, in date, not reserved"
          loading={summary.isLoading}
        />
        <KpiCard
          label="Units in quarantine"
          hint="Stock of quarantined batches"
          value={qty(s?.total_units_quarantined, 0)}
          icon={FlaskConical}
          tone={Number(s?.total_units_quarantined) ? "warning" : "neutral"}
          href="/inventory?batch_status=QUARANTINED"
          loading={summary.isLoading}
        />
        <KpiCard
          label="Products at or below reorder level"
          value={s?.low_stock_products}
          icon={TrendingDown}
          tone={s?.low_stock_products ? "warning" : "neutral"}
          href="/inventory?low_stock=true"
          hint="Usable stock at or below the reorder level"
          loading={summary.isLoading}
        />
      </div>

      <Card className="mt-6">
        <CardHeader className="gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <CardTitle>Stock positions</CardTitle>
            <CardDescription>Sorted by expiry (FEFO).</CardDescription>
          </div>
          <FilterBar isFiltered={isFiltered} onClear={reset}>
            <FilterSelect
              aria-label="Warehouse"
              value={filters.warehouse_id}
              onChange={(e) => setFilters({ warehouse_id: e.target.value })}
            >
              <option value="">All warehouses</option>
              {warehouses.data?.items.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.code}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect aria-label="Product" value={filters.product_id} onChange={(e) => setFilters({ product_id: e.target.value })}>
              <option value="">All products</option>
              {products.data?.items.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.sku}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect
              aria-label="Batch status"
              value={filters.batch_status}
              onChange={(e) => setFilters({ batch_status: e.target.value })}
            >
              <option value="">Any batch status</option>
              {["APPROVED", "PENDING", "QUARANTINED", "REJECTED", "RECALLED", "EXPIRED"].map((s) => (
                <option key={s} value={s}>
                  {humanize(s)}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect aria-label="Low stock" value={filters.low_stock} onChange={(e) => setFilters({ low_stock: e.target.value })}>
              <option value="">All stock levels</option>
              <option value="true">At / below reorder level</option>
            </FilterSelect>
          </FilterBar>
        </CardHeader>
        <CardContent className="p-0">
          {filters.low_stock === "true" && !!s?.low_stock_without_stock?.length && (
            <p className="mx-5 mb-3 rounded-lg border border-warning/30 bg-warning/5 px-4 py-2 text-sm">
              No stock at all, so not listed below: <span className="font-medium">{s.low_stock_without_stock.join(", ")}</span>
            </p>
          )}
          {list.isLoading ? (
            <TableSkeleton />
          ) : list.isError ? (
            <ErrorState error={list.error} onRetry={() => void list.refetch()} />
          ) : !list.data?.items.length ? (
            <EmptyState title="No stock matches these filters" description="Received goods appear here after inspection." />
          ) : (
            <>
              <Table>
                <THead>
                  <TR>
                    <TH>Product</TH>
                    <TH>Batch</TH>
                    <TH>Expiry</TH>
                    <TH>Location</TH>
                    <TH className="text-right">On hand</TH>
                    <TH className="text-right" title="QA-released, in date and not reserved">
                      Available
                    </TH>
                    <TH className="text-right" title="Pending QA, quarantined, rejected, recalled or expired">
                      Held
                    </TH>
                    <TH className="w-10" />
                  </TR>
                </THead>
                <TBody>
                  {list.data.items.map((r) => {
                    const b = batches.data?.[r.batch_id];
                    const days = b ? daysUntil(b.expiry_date) : null;
                    // Usable: QA-released and in date. Anything else on hand is held (pending QC,
                    // quarantined, rejected, recalled or expired) and cannot be issued.
                    const issuable = !!b && b.quality_status === "APPROVED" && b.release_status === "RELEASED" && days !== null && days > 0;
                    const usable = issuable ? Number(r.quantity_available) : 0;
                    const held = Number(r.quantity_on_hand) - Number(r.quantity_reserved) - usable;
                    return (
                      <TR key={r.id}>
                        <TD>
                          <ProductCell {...product(r.product_id)} />
                        </TD>
                        <TD>
                          <span className="font-mono text-xs">{b?.batch_number ?? "…"}</span>
                          {b && (
                            <Badge
                              className="ml-2"
                              tone={b.quality_status === "APPROVED" ? "success" : b.quality_status === "PENDING" ? "warning" : "danger"}
                            >
                              {humanize(b.quality_status)}
                            </Badge>
                          )}
                        </TD>
                        <TD className="whitespace-nowrap">
                          {b ? date(b.expiry_date) : "…"}
                          {days !== null && (
                            <span
                              className={days <= 30 ? "ml-1 text-xs font-medium text-destructive" : "ml-1 text-xs text-muted-foreground"}
                            >
                              {days < 0 ? "expired" : `${days} d`}
                            </span>
                          )}
                        </TD>
                        <TD className="font-mono text-xs">{locationLabel(r.storage_location_id)}</TD>
                        <TD className="text-right tabular">{qty(r.quantity_on_hand)}</TD>
                        <TD className="text-right font-medium tabular">{b ? qty(usable) : "…"}</TD>
                        <TD className="text-right tabular text-muted-foreground">{b && held > 0 ? qty(held) : "-"}</TD>
                        <TD>
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                              <Button variant="ghost" size="icon" aria-label="Row actions">
                                <MoreHorizontal />
                              </Button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent align="end">
                              {canIssue && issuable && (
                                <DropdownMenuItem onSelect={() => setActive({ action: "issue", row: r })}>
                                  <PackageMinus /> Issue stock
                                </DropdownMenuItem>
                              )}
                              <Can perm="inventory.transfer">
                                <DropdownMenuItem onSelect={() => setActive({ action: "transfer", row: r })}>
                                  <ArrowRightLeft /> Transfer…
                                </DropdownMenuItem>
                              </Can>
                              <Can perm="inventory.adjust">
                                <DropdownMenuItem onSelect={() => setActive({ action: "count", row: r })}>
                                  <Scale /> Record count
                                </DropdownMenuItem>
                              </Can>
                              <Can perm="inventory.write_off">
                                <DropdownMenuItem onSelect={() => setActive({ action: "writeoff", row: r })}>
                                  <Trash2 /> Write off…
                                </DropdownMenuItem>
                              </Can>
                              <DropdownMenuItem onSelect={() => setActive({ action: "history", row: r })}>
                                <History /> Movement history
                              </DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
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
                onPage={(p) => setFilters({ page: String(p) })}
              />
            </>
          )}
        </CardContent>
      </Card>

      <IssueDialog row={active?.action === "issue" ? active.row : null} label={label(active?.row ?? null)} onClose={close} />
      <CountDialog row={active?.action === "count" ? active.row : null} label={label(active?.row ?? null)} onClose={close} />
      <WriteOffDialog row={active?.action === "writeoff" ? active.row : null} label={label(active?.row ?? null)} onClose={close} />
      <MovementsDialog row={active?.action === "history" ? active.row : null} label={label(active?.row ?? null)} onClose={close} />
      <TransferDialog row={active?.action === "transfer" ? active.row : null} label={label(active?.row ?? null)} onClose={close} />
    </>
  );
}

export default function InventoryPage() {
  return (
    <Suspense>
      <InventoryView />
    </Suspense>
  );
}
