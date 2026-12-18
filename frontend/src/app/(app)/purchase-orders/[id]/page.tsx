"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Ban, Check, PackagePlus, Send, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { ReasonDialog } from "@/components/app/dialogs";
import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/form-controls";
import { EmptyState, ErrorState, Skeleton, TBody, TD, TH, THead, TR, Table } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { useCan, useMe } from "@/lib/auth";
import { useLabels, useLocationOptions, useProducts, useSuppliers, useWarehouses } from "@/lib/hooks";
import { date, dateTime, humanize, money, qty } from "@/lib/utils";
import { ProductCell } from "@/components/app/product-cell";

type PO = Schemas["PORead"];
type Decision = "approve" | "reject" | "cancel" | "delete";

function ReceiveDialog({ po, open, onOpenChange }: { po: PO; open: boolean; onOpenChange: (o: boolean) => void }) {
  const router = useRouter();
  const qc = useQueryClient();
  const warehouses = useWarehouses();
  const locations = useLocationOptions();
  const { product } = useLabels();
  const [warehouseId, setWarehouseId] = useState("");
  const [receiptNumber, setReceiptNumber] = useState("");
  const outstanding = useMemo(
    () =>
      po.items
        .map((i) => ({ ...i, open: Math.max(0, Number(i.ordered_quantity) - Number(i.received_quantity)) }))
        .filter((i) => i.open > 0),
    [po.items],
  );
  const [rows, setRows] = useState<Record<string, { location: string; quantity: string }>>({});

  useEffect(() => {
    if (open) {
      setReceiptNumber(`GRN-${po.po_number}-${new Date().toISOString().slice(5, 10).replace("-", "")}`);
      setRows(Object.fromEntries(outstanding.map((i) => [i.id, { location: "", quantity: String(i.open) }])));
    }
  }, [open, outstanding, po.po_number]);

  const whLocations = locations.filter((l) => l.warehouseId === warehouseId);

  const receive = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/purchase-orders/{id}/receipts", {
          params: { path: { id: po.id } },
          body: {
            warehouse_id: warehouseId,
            receipt_number: receiptNumber,
            items: outstanding
              .filter((i) => Number(rows[i.id]?.quantity) > 0)
              .map((i) => ({
                product_id: i.product_id,
                storage_location_id: rows[i.id]!.location,
                quantity_received: rows[i.id]!.quantity,
              })),
          },
        }),
      ),
    onSuccess: (r) => {
      toast.success(`Receipt ${r.receipt_number} logged; awaiting QA inspection`);
      void qc.invalidateQueries({ queryKey: ["purchase-orders"] });
      void qc.invalidateQueries({ queryKey: ["receipts"] });
      onOpenChange(false);
      router.push(`/receiving/${r.id}`);
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            receive.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>Receive goods against {po.po_number}</DialogTitle>
            <DialogDescription>Stock stays in receiving quarantine until QA inspects and accepts the receipt.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Warehouse" htmlFor="gr-wh">
              <Select id="gr-wh" value={warehouseId} onChange={(e) => setWarehouseId(e.target.value)} required>
                <option value="">Select warehouse…</option>
                {warehouses.data?.items.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.code} · {w.name}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Receipt number" htmlFor="gr-num">
              <Input id="gr-num" value={receiptNumber} onChange={(e) => setReceiptNumber(e.target.value)} required />
            </Field>
          </div>
          <Table>
            <THead>
              <TR>
                <TH>Product</TH>
                <TH className="text-right">Outstanding</TH>
                <TH>Put-away location</TH>
                <TH className="w-32">Received qty</TH>
              </TR>
            </THead>
            <TBody>
              {outstanding.map((i) => (
                <TR key={i.id}>
                  <TD>
                    <ProductCell {...product(i.product_id)} />
                  </TD>
                  <TD className="text-right tabular">{qty(i.open)}</TD>
                  <TD>
                    <Select
                      aria-label="Location"
                      value={rows[i.id]?.location ?? ""}
                      disabled={!warehouseId}
                      onChange={(e) => setRows((r) => ({ ...r, [i.id]: { ...r[i.id]!, location: e.target.value } }))}
                      required={Number(rows[i.id]?.quantity) > 0}
                    >
                      <option value="">{warehouseId ? "Location…" : "Pick a warehouse first"}</option>
                      {whLocations.map((l) => (
                        <option key={l.id} value={l.id}>
                          {l.label} · {humanize(l.zone)}
                        </option>
                      ))}
                    </Select>
                  </TD>
                  <TD>
                    <Input
                      aria-label="Quantity"
                      type="number"
                      min="0"
                      step="any"
                      value={rows[i.id]?.quantity ?? ""}
                      onChange={(e) => setRows((r) => ({ ...r, [i.id]: { ...r[i.id]!, quantity: e.target.value } }))}
                    />
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={receive.isPending}>
              Log receipt
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function AddLine({ poId }: { poId: string }) {
  const qc = useQueryClient();
  const products = useProducts();
  const [line, setLine] = useState({ product_id: "", ordered_quantity: "", unit_cost: "" });
  const add = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/purchase-orders/{id}/items", { params: { path: { id: poId } }, body: line })),
    onSuccess: () => {
      setLine({ product_id: "", ordered_quantity: "", unit_cost: "" });
      void qc.invalidateQueries({ queryKey: ["purchase-orders"] });
    },
  });
  return (
    <form
      className="grid grid-cols-[1fr_7rem_7rem_auto] gap-2 border-t p-3"
      onSubmit={(e) => {
        e.preventDefault();
        add.mutate();
      }}
    >
      <Select aria-label="Product" value={line.product_id} onChange={(e) => setLine({ ...line, product_id: e.target.value })} required>
        <option value="">Add product…</option>
        {products.data?.items.map((p) => (
          <option key={p.id} value={p.id}>
            {p.sku} · {p.name}
          </option>
        ))}
      </Select>
      <Input
        aria-label="Quantity"
        type="number"
        min="0.0001"
        step="any"
        placeholder="Qty"
        value={line.ordered_quantity}
        onChange={(e) => setLine({ ...line, ordered_quantity: e.target.value })}
        required
      />
      <Input
        aria-label="Unit cost"
        type="number"
        min="0"
        step="0.0001"
        placeholder="Unit cost"
        value={line.unit_cost}
        onChange={(e) => setLine({ ...line, unit_cost: e.target.value })}
        required
      />
      <Button type="submit" variant="outline" loading={add.isPending}>
        Add
      </Button>
    </form>
  );
}

export default function PurchaseOrderDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const { product } = useLabels();
  const suppliers = useSuppliers();
  const canCreate = useCan("purchase_order.create");
  const canApprove = useCan("purchase_order.approve");
  const canReceive = useCan("receipt.create");
  const [decision, setDecision] = useState<Decision | null>(null);
  const [receiving, setReceiving] = useState(false);

  const po = useQuery({
    queryKey: ["purchase-orders", id],
    queryFn: () => unwrap(api.GET("/api/v1/purchase-orders/{id}", { params: { path: { id } } })),
  });
  const receipts = useQuery({
    queryKey: ["purchase-orders", id, "receipts"],
    queryFn: () => unwrap(api.GET("/api/v1/purchase-orders/{id}/receipts", { params: { path: { id } } })),
  });

  const refresh = () => void qc.invalidateQueries({ queryKey: ["purchase-orders"] });
  const path = { params: { path: { id } } };

  const submit = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/purchase-orders/{id}/submit", path)),
    onSuccess: () => {
      toast.success("Submitted for approval");
      refresh();
    },
  });
  const removeLine = useMutation({
    mutationFn: (itemId: string) =>
      unwrap(api.DELETE("/api/v1/purchase-orders/{id}/items/{item_id}", { params: { path: { id, item_id: itemId } } })),
    onSuccess: refresh,
  });

  async function decide(kind: Decision, text: string) {
    if (kind === "approve") await unwrap(api.POST("/api/v1/purchase-orders/{id}/approve", { ...path, body: { comments: text || null } }));
    if (kind === "reject") await unwrap(api.POST("/api/v1/purchase-orders/{id}/reject", { ...path, body: { comments: text } }));
    if (kind === "cancel") await unwrap(api.POST("/api/v1/purchase-orders/{id}/cancel", { ...path, body: { reason: text } }));
    if (kind === "delete") {
      await unwrap(api.DELETE("/api/v1/purchase-orders/{id}", { params: { path: { id }, query: { reason: text } } }));
      toast.success("Draft deleted");
      refresh();
      router.push("/purchase-orders");
      return;
    }
    toast.success(`Purchase order ${kind === "cancel" ? "cancelled" : `${kind}d`}`);
    refresh();
  }

  if (po.isError) return <ErrorState error={po.error} onRetry={() => void po.refetch()} />;
  const p = po.data;
  const s = p?.status;
  const isCreator = p && me && p.created_by === me.id;
  const supplier = suppliers.data?.items.find((x) => x.id === p?.supplier_id);

  return (
    <>
      <Link href="/purchase-orders" className="mb-3 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" /> Purchase orders
      </Link>
      <PageHeader
        title={p ? `Purchase order ${p.po_number}` : "Purchase order"}
        description={supplier ? `Supplier: ${supplier.name}` : undefined}
        actions={
          p && (
            <>
              {canCreate && s === "DRAFT" && (
                <Button onClick={() => submit.mutate()} loading={submit.isPending} disabled={!p.items.length}>
                  <Send /> Submit
                </Button>
              )}
              {canApprove && s === "PENDING_APPROVAL" && (
                <>
                  <Button onClick={() => setDecision("approve")} disabled={!!isCreator}>
                    <Check /> Approve
                  </Button>
                  <Button variant="outline" onClick={() => setDecision("reject")} disabled={!!isCreator}>
                    <X /> Reject
                  </Button>
                </>
              )}
              {canReceive && (s === "APPROVED" || s === "PARTIALLY_RECEIVED") && (
                <Button onClick={() => setReceiving(true)}>
                  <PackagePlus /> Receive goods
                </Button>
              )}
              {canCreate && (s === "DRAFT" || s === "PENDING_APPROVAL" || s === "APPROVED") && (
                <Button variant="ghost" onClick={() => setDecision("cancel")}>
                  <Ban /> Cancel PO
                </Button>
              )}
              {canCreate && s === "DRAFT" && (
                <Button variant="ghost" onClick={() => setDecision("delete")} aria-label="Delete draft">
                  <Trash2 />
                </Button>
              )}
            </>
          )
        }
      />

      {p && canApprove && s === "DRAFT" && !isCreator && (
        <p role="note" className="mb-4 rounded-lg border border-primary/20 bg-primary/5 px-4 py-3 text-sm">
          This purchase order is still a draft. It can be approved once the person who created it presses <strong>Submit</strong>.
        </p>
      )}
      {p && canApprove && s === "PENDING_APPROVAL" && isCreator && (
        <p role="note" className="mb-4 rounded-lg border border-primary/20 bg-primary/5 px-4 py-3 text-sm">
          You created this purchase order, so another person must approve or reject it (separation of duties).
        </p>
      )}
      {!p ? (
        <Skeleton className="h-60" />
      ) : (
        <div className="grid gap-4 lg:grid-cols-3">
          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Lines</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              <Table>
                <THead>
                  <TR>
                    <TH>Product</TH>
                    <TH className="text-right">Ordered</TH>
                    <TH className="text-right">Received</TH>
                    <TH className="text-right">Unit cost</TH>
                    <TH className="text-right">Line total</TH>
                    {s === "DRAFT" && <TH />}
                  </TR>
                </THead>
                <TBody>
                  {p.items.map((i) => (
                    <TR key={i.id}>
                      <TD>
                        <ProductCell {...product(i.product_id)} />
                      </TD>
                      <TD className="text-right tabular">{qty(i.ordered_quantity)}</TD>
                      <TD className="text-right tabular">{qty(i.received_quantity)}</TD>
                      <TD className="text-right tabular">{money(i.unit_cost, p.currency)}</TD>
                      <TD className="text-right tabular">{money(i.total_cost, p.currency)}</TD>
                      {s === "DRAFT" && (
                        <TD className="w-10">
                          <Button variant="ghost" size="icon" aria-label="Remove line" onClick={() => removeLine.mutate(i.id)}>
                            <Trash2 />
                          </Button>
                        </TD>
                      )}
                    </TR>
                  ))}
                </TBody>
              </Table>
              {s === "DRAFT" && canCreate && <AddLine poId={id} />}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Summary</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-2 text-sm">
              <div className="flex justify-between">
                <span className="text-muted-foreground">Status</span>
                <StatusBadge status={p.status} />
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Order date</span>
                {date(p.order_date)}
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Expected</span>
                {date(p.expected_delivery_date)}
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Subtotal</span>
                <span className="tabular">{money(p.subtotal, p.currency)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-muted-foreground">Tax</span>
                <span className="tabular">{money(p.tax, p.currency)}</span>
              </div>
              <div className="flex justify-between border-t pt-2 font-semibold">
                <span>Total</span>
                <span className="tabular">{money(p.total, p.currency)}</span>
              </div>
              {p.approved_at && <p className="text-xs text-muted-foreground">Approved {dateTime(p.approved_at)}</p>}
              {p.notes && <p className="whitespace-pre-wrap border-t pt-2 text-muted-foreground">{p.notes}</p>}
            </CardContent>
          </Card>
          <Card className="lg:col-span-3">
            <CardHeader>
              <CardTitle>Deliveries received</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {receipts.data?.length ? (
                <Table>
                  <THead>
                    <TR>
                      <TH>Receipt</TH>
                      <TH>Status</TH>
                      <TH>Received</TH>
                      <TH className="text-right">Lines</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {receipts.data.map((r) => (
                      <TR key={r.id}>
                        <TD>
                          <Link href={`/receiving/${r.id}`} className="font-mono text-sm text-primary hover:underline">
                            {r.receipt_number}
                          </Link>
                        </TD>
                        <TD>
                          <StatusBadge status={r.status} />
                        </TD>
                        <TD>{dateTime(r.received_at)}</TD>
                        <TD className="text-right tabular">{r.items.length}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              ) : (
                <EmptyState title="Nothing received yet" />
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {p && <ReceiveDialog po={p} open={receiving} onOpenChange={setReceiving} />}
      <ReasonDialog
        open={!!decision}
        onOpenChange={(o) => !o && setDecision(null)}
        title={
          decision === "approve"
            ? "Approve purchase order"
            : decision === "reject"
              ? "Reject purchase order"
              : decision === "cancel"
                ? "Cancel purchase order"
                : "Delete draft"
        }
        description={decision === "approve" ? "Approval is recorded against your name in the audit trail." : undefined}
        label={decision === "cancel" || decision === "delete" ? "Reason" : "Comments"}
        optional={decision === "approve"}
        destructive={decision !== "approve"}
        confirmLabel={
          decision === "approve" ? "Approve" : decision === "reject" ? "Reject" : decision === "cancel" ? "Cancel PO" : "Delete"
        }
        onConfirm={(t) => decide(decision!, t)}
      />
    </>
  );
}
