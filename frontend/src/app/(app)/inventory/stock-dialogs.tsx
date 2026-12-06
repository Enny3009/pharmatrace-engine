"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/badge";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/form-controls";
import { TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { type Schemas, api, idempotencyKey, unwrap } from "@/lib/api/client";
import { useLocationOptions, useUserName } from "@/lib/hooks";
import { dateTime, humanize, qty, shortId } from "@/lib/utils";

type Inventory = Schemas["InventoryRead"];

function useInvalidateStock() {
  const qc = useQueryClient();
  return () => {
    void qc.invalidateQueries({ queryKey: ["inventory"] });
    void qc.invalidateQueries({ queryKey: ["reports"] });
    void qc.invalidateQueries({ queryKey: ["movements"] });
  };
}

export function IssueDialog({ row, label, onClose }: { row: Inventory | null; label: string; onClose: () => void }) {
  const invalidate = useInvalidateStock();
  const [quantity, setQuantity] = React.useState("");
  const [reference, setReference] = React.useState("DISPATCH");
  const [reason, setReason] = React.useState("");
  // One key per dialog opening: a double-click or network retry replays instead of issuing twice.
  const key = React.useMemo(() => (row ? idempotencyKey() : ""), [row]);

  const issue = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/stock-movements/issue", {
          headers: { "Idempotency-Key": key },
          body: {
            inventory_id: row!.id,
            quantity,
            reference_type: reference,
            reference_id: crypto.randomUUID(),
            reason,
            expected_version: row!.version,
          },
        }),
      ),
    onSuccess: () => {
      toast.success(`Issued ${quantity} units`);
      invalidate();
      onClose();
    },
  });

  React.useEffect(() => {
    if (row) {
      setQuantity("");
      setReason("");
    }
  }, [row]);

  return (
    <Dialog open={!!row} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            issue.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>Issue stock</DialogTitle>
            <DialogDescription>
              {label} · available <strong className="tabular">{qty(row?.quantity_available)}</strong> · version {row?.version}
            </DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Quantity" htmlFor="issue-qty">
              <Input
                id="issue-qty"
                type="number"
                min="0.0001"
                step="any"
                value={quantity}
                onChange={(e) => setQuantity(e.target.value)}
                required
              />
            </Field>
            <Field required label="Purpose" htmlFor="issue-ref">
              <Select id="issue-ref" value={reference} onChange={(e) => setReference(e.target.value)}>
                <option value="DISPATCH">Dispatch</option>
                <option value="BATCH_ALLOCATION">Formulation / batch allocation</option>
                <option value="CLINICAL_TRIAL">Clinical trial</option>
                <option value="SAMPLE">QC sample</option>
              </Select>
            </Field>
          </div>
          <Field label="Reason" htmlFor="issue-reason" hint="Recorded in the movement ledger and audit trail.">
            <Textarea id="issue-reason" value={reason} onChange={(e) => setReason(e.target.value)} minLength={5} required />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={issue.isPending}>
              Issue
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function CountDialog({ row, label, onClose }: { row: Inventory | null; label: string; onClose: () => void }) {
  const invalidate = useInvalidateStock();
  const [counted, setCounted] = React.useState("");
  const [reason, setReason] = React.useState("");
  React.useEffect(() => {
    if (row) {
      setCounted(String(Number(row.quantity_on_hand)));
      setReason("");
    }
  }, [row]);

  const submit = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/api/v1/inventory/adjustments", { body: { inventory_id: row!.id, actual_quantity: counted, reason } })),
    onSuccess: (adj) => {
      toast.success(adj.status === "COMPLETED" ? "Count applied" : "Variance above threshold: sent for second-person approval");
      invalidate();
      onClose();
    },
  });

  const diff = row ? Number(counted || 0) - Number(row.quantity_on_hand) : 0;
  return (
    <Dialog open={!!row} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            submit.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>Record cycle count</DialogTitle>
            <DialogDescription>
              {label} · system quantity <strong className="tabular">{qty(row?.quantity_on_hand)}</strong>
            </DialogDescription>
          </DialogHeader>
          <Field
            label="Counted quantity"
            htmlFor="count-qty"
            hint={`Variance ${diff > 0 ? "+" : ""}${qty(diff)}. Variances of 10 or more need approval by another person.`}
          >
            <Input id="count-qty" type="number" min="0" step="any" value={counted} onChange={(e) => setCounted(e.target.value)} required />
          </Field>
          <Field label="Reason" htmlFor="count-reason">
            <Textarea id="count-reason" value={reason} onChange={(e) => setReason(e.target.value)} minLength={5} required />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={submit.isPending}>
              Submit count
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function WriteOffDialog({ row, label, onClose }: { row: Inventory | null; label: string; onClose: () => void }) {
  const invalidate = useInvalidateStock();
  const [quantity, setQuantity] = React.useState("");
  const [category, setCategory] = React.useState("DAMAGE");
  const [reason, setReason] = React.useState("");
  const [password, setPassword] = React.useState("");
  React.useEffect(() => {
    if (row) {
      setQuantity("");
      setReason("");
      setPassword("");
    }
  }, [row]);

  const writeOff = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/stock-movements/write-off", {
          body: {
            inventory_id: row!.id,
            quantity,
            category: category as Schemas["StockWriteOffRequest"]["category"],
            reason,
            reauth_password: password,
            expected_version: row!.version,
          },
        }),
      ),
    onSuccess: () => {
      toast.success("Write-off signed and recorded");
      invalidate();
      onClose();
    },
    onError: () => setPassword(""),
  });

  return (
    <Dialog open={!!row} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            writeOff.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>Write off stock</DialogTitle>
            <DialogDescription>{label}. Permanent removal; requires your electronic signature (21 CFR Part 11).</DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Quantity" htmlFor="wo-qty">
              <Input
                id="wo-qty"
                type="number"
                min="0.0001"
                step="any"
                value={quantity}
                onChange={(e) => setQuantity(e.target.value)}
                required
              />
            </Field>
            <Field required label="Category" htmlFor="wo-cat">
              <Select id="wo-cat" value={category} onChange={(e) => setCategory(e.target.value)}>
                <option value="DAMAGE">Damage</option>
                <option value="EXPIRY">Expiry</option>
                <option value="RECALL">Recall</option>
                <option value="DESTRUCTION">Destruction</option>
              </Select>
            </Field>
          </div>
          <Field label="Reason" htmlFor="wo-reason">
            <Textarea id="wo-reason" value={reason} onChange={(e) => setReason(e.target.value)} minLength={5} required />
          </Field>
          <Field label="Re-enter your password to sign" htmlFor="wo-pw">
            <Input
              id="wo-pw"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="destructive" loading={writeOff.isPending}>
              Sign write-off
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function TransferDialog({ row, label, onClose }: { row: Inventory | null; label: string; onClose: () => void }) {
  const invalidate = useInvalidateStock();
  const locations = useLocationOptions();
  const [destination, setDestination] = React.useState("");
  const [quantity, setQuantity] = React.useState("");
  const [notes, setNotes] = React.useState("");
  React.useEffect(() => {
    if (row) {
      setDestination("");
      setQuantity("");
      setNotes("");
    }
  }, [row]);

  const create = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/transfers", {
          body: {
            product_id: row!.product_id,
            batch_id: row!.batch_id,
            source_location_id: row!.storage_location_id,
            destination_location_id: destination,
            quantity,
            notes: notes || null,
          },
        }),
      ),
    onSuccess: () => {
      toast.success("Transfer requested: awaiting approval");
      invalidate();
      onClose();
    },
  });

  return (
    <Dialog open={!!row} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            create.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>Request stock transfer</DialogTitle>
            <DialogDescription>
              {label} · available <strong className="tabular">{qty(row?.quantity_available)}</strong>. Needs approval by someone other than
              you; the destination must match the product&apos;s temperature zone.
            </DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-[1fr_8rem] gap-3">
            <Field label="Destination" htmlFor="tr-dest">
              <Select id="tr-dest" value={destination} onChange={(e) => setDestination(e.target.value)} required>
                <option value="">Select location…</option>
                {locations
                  .filter((l) => l.id !== row?.storage_location_id)
                  .map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.label} · {humanize(l.zone)}
                    </option>
                  ))}
              </Select>
            </Field>
            <Field label="Quantity" htmlFor="tr-qty">
              <Input
                id="tr-qty"
                type="number"
                min="0.0001"
                step="any"
                value={quantity}
                onChange={(e) => setQuantity(e.target.value)}
                required
              />
            </Field>
          </div>
          <Field label="Notes" htmlFor="tr-notes">
            <Textarea id="tr-notes" value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={create.isPending}>
              Request transfer
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function MovementsDialog({ row, label, onClose }: { row: Inventory | null; label: string; onClose: () => void }) {
  const userName = useUserName();
  const movements = useQuery({
    queryKey: ["movements", "inventory", row?.id],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/inventory/{inventory_id}/movements", {
          params: { path: { inventory_id: row!.id }, query: { limit: 50 } },
        }),
      ),
    enabled: !!row,
  });
  return (
    <Dialog open={!!row} onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide>
        <DialogHeader>
          <DialogTitle>Movement history</DialogTitle>
          <DialogDescription>{label} · immutable stock ledger</DialogDescription>
        </DialogHeader>
        {movements.isLoading ? (
          <TableSkeleton rows={4} cols={4} />
        ) : (
          <Table>
            <THead>
              <TR>
                <TH>When</TH>
                <TH>By</TH>
                <TH>Type</TH>
                <TH className="text-right">Qty</TH>
                <TH>Reference</TH>
                <TH>Reason</TH>
              </TR>
            </THead>
            <TBody>
              {movements.data?.items.map((m) => (
                <TR key={m.id}>
                  <TD className="whitespace-nowrap text-xs">{dateTime(m.created_at)}</TD>
                  <TD className="whitespace-nowrap text-xs">{userName(m.performed_by)}</TD>
                  <TD>
                    <StatusBadge status={m.movement_type} />
                  </TD>
                  <TD className="text-right tabular">{qty(m.quantity)}</TD>
                  <TD className="text-xs">
                    {humanize(m.reference_type)} <span className="font-mono text-muted-foreground">{shortId(m.reference_id)}</span>
                  </TD>
                  <TD className="max-w-60 truncate text-xs" title={m.reason}>
                    {m.reason}
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
        )}
      </DialogContent>
    </Dialog>
  );
}
