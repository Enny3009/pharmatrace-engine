"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Suspense, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/form-controls";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { Can } from "@/lib/auth";
import { clean, useProducts, useSuppliers, useUrlState } from "@/lib/hooks";
import { CURRENCIES, date, humanize, money } from "@/lib/utils";
import { FilterBar, FilterSelect } from "@/components/ui/filter-bar";

const DEFAULTS = { page: "1", status: "", supplier_id: "" };
const STATUSES = ["DRAFT", "PENDING_APPROVAL", "APPROVED", "PARTIALLY_RECEIVED", "RECEIVED", "CANCELLED", "REJECTED"];

type Line = { product_id: string; ordered_quantity: string; unit_cost: string };

function CreatePoDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const router = useRouter();
  const qc = useQueryClient();
  const suppliers = useSuppliers(true);
  const products = useProducts();
  const [supplierId, setSupplierId] = useState("");
  const [poNumber, setPoNumber] = useState("");
  const [expected, setExpected] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [tax, setTax] = useState("0");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<Line[]>([{ product_id: "", ordered_quantity: "", unit_cost: "" }]);

  const patch = (i: number, p: Partial<Line>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...p } : l)));
  const subtotal = lines.reduce((s, l) => s + Number(l.ordered_quantity || 0) * Number(l.unit_cost || 0), 0);

  const create = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/purchase-orders", {
          body: {
            supplier_id: supplierId,
            po_number: poNumber,
            currency,
            tax,
            expected_delivery_date: expected || null,
            notes: notes || null,
            items: lines,
          },
        }),
      ),
    onSuccess: (po) => {
      toast.success(`Draft ${po.po_number} created`);
      void qc.invalidateQueries({ queryKey: ["purchase-orders"] });
      onOpenChange(false);
      router.push(`/purchase-orders/${po.id}`);
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>New purchase order</DialogTitle>
            <DialogDescription>Created as a draft. Only approved, active suppliers can be ordered from.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Supplier" htmlFor="po-sup">
              <Select id="po-sup" value={supplierId} onChange={(e) => setSupplierId(e.target.value)} required>
                <option value="">Select supplier…</option>
                {suppliers.data?.items.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.supplier_code} · {s.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="PO number" htmlFor="po-num">
              <Input id="po-num" value={poNumber} onChange={(e) => setPoNumber(e.target.value)} placeholder="PO-2026-0001" required />
            </Field>
            <Field label="Expected delivery" htmlFor="po-exp">
              <Input id="po-exp" type="date" value={expected} onChange={(e) => setExpected(e.target.value)} />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field required label="Currency" htmlFor="po-cur">
                <Select id="po-cur" value={currency} onChange={(e) => setCurrency(e.target.value)}>
                  {CURRENCIES.map(([code, name]) => (
                    <option key={code} value={code}>
                      {code} · {name}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Tax" htmlFor="po-tax">
                <Input id="po-tax" type="number" min="0" step="0.01" value={tax} onChange={(e) => setTax(e.target.value)} />
              </Field>
            </div>
          </div>

          <div className="grid gap-2">
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium">Lines</span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setLines((ls) => [...ls, { product_id: "", ordered_quantity: "", unit_cost: "" }])}
              >
                <Plus /> Add line
              </Button>
            </div>
            {lines.map((l, i) => (
              <div key={i} className="grid grid-cols-[1fr_7rem_7rem_auto] gap-2">
                <Select
                  aria-label={`Line ${i + 1} product`}
                  value={l.product_id}
                  onChange={(e) => patch(i, { product_id: e.target.value })}
                  required
                >
                  <option value="">Product…</option>
                  {products.data?.items.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.sku} · {p.name}
                    </option>
                  ))}
                </Select>
                <Input
                  aria-label={`Line ${i + 1} quantity`}
                  type="number"
                  min="0.0001"
                  step="any"
                  placeholder="Qty"
                  value={l.ordered_quantity}
                  onChange={(e) => patch(i, { ordered_quantity: e.target.value })}
                  required
                />
                <Input
                  aria-label={`Line ${i + 1} unit cost`}
                  type="number"
                  min="0"
                  step="0.0001"
                  placeholder="Unit cost"
                  value={l.unit_cost}
                  onChange={(e) => patch(i, { unit_cost: e.target.value })}
                  required
                />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={`Remove line ${i + 1}`}
                  disabled={lines.length === 1}
                  onClick={() => setLines((ls) => ls.filter((_, j) => j !== i))}
                >
                  <Trash2 />
                </Button>
              </div>
            ))}
            <p className="text-right text-sm text-muted-foreground">
              Subtotal <span className="tabular font-medium text-foreground">{money(subtotal, currency || "USD")}</span> + tax{" "}
              {money(tax || 0, currency || "USD")}
            </p>
          </div>
          <Field label="Notes" htmlFor="po-notes">
            <Textarea id="po-notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={create.isPending}>
              Create draft
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function PurchaseOrdersView() {
  const [f, set, { isFiltered, reset }] = useUrlState(DEFAULTS);
  const [creating, setCreating] = useState(false);
  const suppliers = useSuppliers();
  const supplierName = (id: string) => suppliers.data?.items.find((s) => s.id === id)?.name ?? id.slice(0, 8);

  const list = useQuery({
    queryKey: ["purchase-orders", "list", f],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/purchase-orders", {
          params: { query: clean({ page: Number(f.page), limit: 25, status: f.status, supplier_id: f.supplier_id }) },
        }),
      ),
  });

  return (
    <>
      <PageHeader
        title="Purchase orders"
        description="Orders go from draft to approval to receiving. Someone other than the author must approve each order."
        actions={
          <Can perm="purchase_order.create">
            <Button onClick={() => setCreating(true)}>
              <Plus /> New purchase order
            </Button>
          </Can>
        }
      />
      <Card>
        <CardHeader>
          <FilterBar isFiltered={isFiltered} onClear={reset}>
            <FilterSelect aria-label="Status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
              <option value="">All statuses</option>
              {STATUSES.map((s) => (
                <option key={s} value={s}>
                  {humanize(s)}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect aria-label="Supplier" value={f.supplier_id} onChange={(e) => set({ supplier_id: e.target.value })}>
              <option value="">All suppliers</option>
              {suppliers.data?.items.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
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
            <EmptyState title="No purchase orders" description="Create a draft PO against an approved supplier to start procurement." />
          ) : (
            <>
              <Table>
                <THead>
                  <TR>
                    <TH>PO number</TH>
                    <TH>Supplier</TH>
                    <TH>Status</TH>
                    <TH>Ordered</TH>
                    <TH>Expected</TH>
                    <TH className="text-right">Lines</TH>
                    <TH className="text-right">Total</TH>
                  </TR>
                </THead>
                <TBody>
                  {list.data.items.map((po) => (
                    <TR key={po.id}>
                      <TD>
                        <Link href={`/purchase-orders/${po.id}`} className="font-mono text-sm font-medium text-primary hover:underline">
                          {po.po_number}
                        </Link>
                      </TD>
                      <TD>{supplierName(po.supplier_id)}</TD>
                      <TD>
                        <StatusBadge status={po.status} />
                      </TD>
                      <TD>{date(po.order_date)}</TD>
                      <TD>{date(po.expected_delivery_date)}</TD>
                      <TD className="text-right tabular">{po.items.length}</TD>
                      <TD className="text-right tabular">{money(po.total, po.currency)}</TD>
                    </TR>
                  ))}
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
      <CreatePoDialog open={creating} onOpenChange={setCreating} />
    </>
  );
}

export default function PurchaseOrdersPage() {
  return (
    <Suspense>
      <PurchaseOrdersView />
    </Suspense>
  );
}
