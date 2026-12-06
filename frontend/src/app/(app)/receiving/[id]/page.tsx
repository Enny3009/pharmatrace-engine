"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCheck, ClipboardCheck, X } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useState } from "react";
import { toast } from "sonner";

import { ReasonDialog } from "@/components/app/dialogs";
import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/form-controls";
import { EmptyState, ErrorState, Skeleton, TBody, TD, TH, THead, TR, Table } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { useCan } from "@/lib/auth";
import { useLabels } from "@/lib/hooks";
import { dateTime, humanize, qty } from "@/lib/utils";
import { ProductCell } from "@/components/app/product-cell";

type Receipt = Schemas["GoodsReceiptRead"];

function useInvalidate() {
  const qc = useQueryClient();
  return () => {
    for (const k of ["receipts", "purchase-orders", "batches", "inventory"]) void qc.invalidateQueries({ queryKey: [k] });
  };
}

function InspectDialog({ receipt, open, onOpenChange }: { receipt: Receipt; open: boolean; onOpenChange: (o: boolean) => void }) {
  const invalidate = useInvalidate();
  const [result, setResult] = useState<"PASSED" | "CONDITIONAL" | "FAILED">("PASSED");
  const [notes, setNotes] = useState("");
  useEffect(() => {
    if (open) {
      setResult("PASSED");
      setNotes("");
    }
  }, [open]);

  const inspect = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/goods-receipts/{receipt_id}/inspect", {
          params: { path: { receipt_id: receipt.id } },
          body: { result, notes: notes || null },
        }),
      ),
    onSuccess: () => {
      toast.success(result === "FAILED" ? "Inspection failed: receipt rejected" : "Inspection recorded");
      invalidate();
      onOpenChange(false);
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            inspect.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>Record QA inspection</DialogTitle>
            <DialogDescription>
              Receipt {receipt.receipt_number}. A FAILED result rejects the whole receipt. You cannot inspect a receipt you logged yourself.
            </DialogDescription>
          </DialogHeader>
          <Field required label="Result" htmlFor="insp-res">
            <Select id="insp-res" value={result} onChange={(e) => setResult(e.target.value as typeof result)}>
              <option value="PASSED">Passed</option>
              <option value="CONDITIONAL">Conditional (accept with deviation)</option>
              <option value="FAILED">Failed (reject receipt)</option>
            </Select>
          </Field>
          <Field label="Observations" htmlFor="insp-notes" hint="Packaging condition, documentation, data-logger review, sampling.">
            <Textarea id="insp-notes" value={notes} onChange={(e) => setNotes(e.target.value)} required={result !== "PASSED"} />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" variant={result === "FAILED" ? "destructive" : "default"} loading={inspect.isPending}>
              Record result
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function AcceptDialog({ receipt, open, onOpenChange }: { receipt: Receipt; open: boolean; onOpenChange: (o: boolean) => void }) {
  const invalidate = useInvalidate();
  const { product } = useLabels();
  const [form, setForm] = useState({ batch_number: "", lot_number: "", manufacturing_date: "", expiry_date: "" });
  const [accepted, setAccepted] = useState<Record<string, string>>({});
  useEffect(() => {
    if (open) setAccepted(Object.fromEntries(receipt.items.map((i) => [i.id, String(Number(i.quantity_received))])));
  }, [open, receipt.items]);

  const accept = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/goods-receipts/{receipt_id}/accept", {
          params: { path: { receipt_id: receipt.id } },
          body: {
            ...form,
            accepted_quantities: receipt.items.map((i) => ({ item_id: i.id, quantity: accepted[i.id] ?? "0" })),
          },
        }),
      ),
    onSuccess: (r) => {
      toast.success(
        r.status === "PARTIALLY_ACCEPTED" ? "Partially accepted; rejected units recorded" : "Accepted: batch created, pending release",
      );
      invalidate();
      onOpenChange(false);
    },
  });

  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            accept.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>Accept receipt into stock</DialogTitle>
            <DialogDescription>
              Creates a batch per product with the details from the supplier&apos;s certificate. Stock arrives as PENDING and cannot be
              issued until QA signs the batch release.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Batch number" htmlFor="acc-batch">
              <Input id="acc-batch" value={form.batch_number} onChange={set("batch_number")} required />
            </Field>
            <Field label="Lot number" htmlFor="acc-lot">
              <Input id="acc-lot" value={form.lot_number} onChange={set("lot_number")} required />
            </Field>
            <Field label="Manufacturing date" htmlFor="acc-mfg">
              <Input id="acc-mfg" type="date" value={form.manufacturing_date} onChange={set("manufacturing_date")} required />
            </Field>
            <Field label="Expiry date" htmlFor="acc-exp">
              <Input id="acc-exp" type="date" value={form.expiry_date} onChange={set("expiry_date")} required />
            </Field>
          </div>
          <Table>
            <THead>
              <TR>
                <TH>Product</TH>
                <TH className="text-right">Received</TH>
                <TH className="w-36">Accept qty</TH>
              </TR>
            </THead>
            <TBody>
              {receipt.items.map((i) => (
                <TR key={i.id}>
                  <TD>
                    <ProductCell {...product(i.product_id)} />
                  </TD>
                  <TD className="text-right tabular">{qty(i.quantity_received)}</TD>
                  <TD>
                    <Input
                      aria-label="Accepted quantity"
                      type="number"
                      min="0"
                      max={Number(i.quantity_received)}
                      step="any"
                      value={accepted[i.id] ?? ""}
                      onChange={(e) => setAccepted({ ...accepted, [i.id]: e.target.value })}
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
            <Button type="submit" loading={accept.isPending}>
              Accept
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export default function ReceiptDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const invalidate = useInvalidate();
  const { product, locationLabel } = useLabels();
  const canInspect = useCan("inspection.perform");
  const [dialog, setDialog] = useState<"inspect" | "accept" | "reject" | null>(null);

  const receipt = useQuery({
    queryKey: ["receipts", id],
    queryFn: () => unwrap(api.GET("/api/v1/goods-receipts/{receipt_id}", { params: { path: { receipt_id: id } } })),
  });
  const po = useQuery({
    queryKey: ["purchase-orders", receipt.data?.purchase_order_id],
    queryFn: () => unwrap(api.GET("/api/v1/purchase-orders/{id}", { params: { path: { id: receipt.data!.purchase_order_id } } })),
    enabled: !!receipt.data,
  });

  if (receipt.isError) return <ErrorState error={receipt.error} onRetry={() => void receipt.refetch()} />;
  const r = receipt.data;
  const passed = r?.inspections.some((i) => i.result === "PASSED" || i.result === "CONDITIONAL");

  return (
    <>
      <Link href="/receiving" className="mb-3 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" /> Receiving
      </Link>
      <PageHeader
        title={r ? `Receipt ${r.receipt_number}` : "Receipt"}
        description={
          po.data ? (
            <>
              Against{" "}
              <Link href={`/purchase-orders/${po.data.id}`} className="text-primary hover:underline">
                Purchase order {po.data.po_number}
              </Link>{" "}
              · received {dateTime(r?.received_at)}
            </>
          ) : undefined
        }
        actions={
          r &&
          canInspect && (
            <>
              {r.status === "PENDING" && (
                <Button onClick={() => setDialog("inspect")}>
                  <ClipboardCheck /> Inspect
                </Button>
              )}
              {r.status === "INSPECTED" && passed && (
                <Button onClick={() => setDialog("accept")}>
                  <CheckCheck /> Accept
                </Button>
              )}
              {(r.status === "PENDING" || r.status === "INSPECTED") && (
                <Button variant="outline" onClick={() => setDialog("reject")}>
                  <X /> Reject
                </Button>
              )}
            </>
          )
        }
      />

      {!r ? (
        <Skeleton className="h-60" />
      ) : (
        <div className="grid gap-4">
          <Card>
            <CardHeader className="flex-row items-center justify-between">
              <CardTitle>Lines</CardTitle>
              <StatusBadge status={r.status} />
            </CardHeader>
            <CardContent className="p-0">
              <Table>
                <THead>
                  <TR>
                    <TH>Product</TH>
                    <TH>Location</TH>
                    <TH className="text-right">Received</TH>
                    <TH className="text-right">Accepted</TH>
                    <TH className="text-right">Rejected</TH>
                    <TH>Batch</TH>
                  </TR>
                </THead>
                <TBody>
                  {r.items.map((i) => (
                    <TR key={i.id}>
                      <TD>
                        <ProductCell {...product(i.product_id)} />
                      </TD>
                      <TD className="font-mono text-xs">{locationLabel(i.storage_location_id)}</TD>
                      <TD className="text-right tabular">{qty(i.quantity_received)}</TD>
                      <TD className="text-right tabular">{qty(i.quantity_accepted)}</TD>
                      <TD className="text-right tabular">{qty(i.quantity_rejected)}</TD>
                      <TD>
                        {i.batch_id ? (
                          <Link href={`/batches/${i.batch_id}`} className="text-sm text-primary hover:underline">
                            View batch
                          </Link>
                        ) : (
                          "-"
                        )}
                      </TD>
                    </TR>
                  ))}
                </TBody>
              </Table>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Inspections</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {r.inspections.length ? (
                <Table>
                  <THead>
                    <TR>
                      <TH>When</TH>
                      <TH>Type</TH>
                      <TH>Result</TH>
                      <TH>Notes</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {r.inspections.map((i) => (
                      <TR key={i.id}>
                        <TD>{dateTime(i.inspected_at ?? i.created_at)}</TD>
                        <TD>{humanize(i.inspection_type)}</TD>
                        <TD>
                          <StatusBadge status={i.result} />
                        </TD>
                        <TD className="max-w-96 whitespace-pre-wrap text-sm">{i.notes ?? "-"}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              ) : (
                <EmptyState title="Not inspected yet" description="QA must inspect before stock can be accepted." />
              )}
            </CardContent>
          </Card>
          {r.notes && (
            <Card>
              <CardContent className="whitespace-pre-wrap pt-4 text-sm text-muted-foreground">{r.notes}</CardContent>
            </Card>
          )}
        </div>
      )}

      {r && (
        <>
          <InspectDialog receipt={r} open={dialog === "inspect"} onOpenChange={(o) => setDialog(o ? "inspect" : null)} />
          <AcceptDialog receipt={r} open={dialog === "accept"} onOpenChange={(o) => setDialog(o ? "accept" : null)} />
          <ReasonDialog
            open={dialog === "reject"}
            onOpenChange={(o) => !o && setDialog(null)}
            title="Reject receipt"
            description="The goods are not taken into stock. Recorded in the audit trail."
            label="Reason"
            destructive
            confirmLabel="Reject receipt"
            onConfirm={async (reason) => {
              await unwrap(
                api.POST("/api/v1/goods-receipts/{receipt_id}/reject", { params: { path: { receipt_id: id } }, body: { reason } }),
              );
              toast.success("Receipt rejected");
              invalidate();
            }}
          />
        </>
      )}
    </>
  );
}
