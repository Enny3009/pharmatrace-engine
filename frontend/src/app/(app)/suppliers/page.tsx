"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MoreHorizontal, Plus } from "lucide-react";
import { Suspense, useEffect, useState } from "react";
import { toast } from "sonner";

import { DeleteDialog, type DeleteTarget, SelectCheckbox, SelectionBar, useSelection } from "@/components/app/bulk-delete";
import { ReasonDialog } from "@/components/app/dialogs";
import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Textarea, CountrySelect } from "@/components/ui/form-controls";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/menus";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { Can, useCan } from "@/lib/auth";
import { clean, useUrlState } from "@/lib/hooks";
import { date, humanize } from "@/lib/utils";
import { FilterBar, FilterSelect, SearchInput } from "@/components/ui/filter-bar";
import { countryName } from "@/lib/countries";

type Supplier = Schemas["SupplierRead"];
type Action = "review" | "approve" | "reject" | "suspend" | "reactivate" | "delete";
const DEFAULTS = { page: "1", search: "", status: "", compliance_status: "" };
const EMPTY = { supplier_code: "", name: "", registration_number: "", contact_name: "", email: "", phone: "", address: "", country: "" };

function SupplierForm({ supplier, open, onOpenChange }: { supplier: Supplier | null; open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState(EMPTY);
  useEffect(() => {
    if (open)
      setForm(
        supplier
          ? {
              supplier_code: supplier.supplier_code,
              name: supplier.name,
              registration_number: supplier.registration_number ?? "",
              contact_name: supplier.contact_name ?? "",
              email: supplier.email ?? "",
              phone: supplier.phone ?? "",
              address: supplier.address ?? "",
              country: supplier.country ?? "",
            }
          : EMPTY,
      );
  }, [open, supplier]);

  const save = useMutation({
    mutationFn: () => {
      const { supplier_code, ...rest } = form;
      const body = Object.fromEntries(Object.entries(rest).map(([k, v]) => [k, v || null])) as typeof rest;
      return supplier
        ? unwrap(api.PATCH("/api/v1/suppliers/{supplier_id}", { params: { path: { supplier_id: supplier.id } }, body: body as never }))
        : unwrap(api.POST("/api/v1/suppliers", { body: { ...body, supplier_code, name: form.name } }));
    },
    onSuccess: (s) => {
      toast.success(supplier ? "Supplier updated" : `Supplier ${s.supplier_code} created; pending qualification`);
      void qc.invalidateQueries({ queryKey: ["suppliers"] });
      void qc.invalidateQueries({ queryKey: ["lookup", "suppliers"] });
      onOpenChange(false);
    },
  });

  const bind = (k: keyof typeof EMPTY) => ({
    id: `sup-${k}`,
    value: form[k],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) =>
      setForm({ ...form, [k]: e.target.value }),
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>{supplier ? `Edit ${supplier.name}` : "New supplier"}</DialogTitle>
            <DialogDescription>New suppliers start PENDING and cannot be ordered from until QA approves them.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Supplier code" htmlFor="sup-supplier_code">
              <Input {...bind("supplier_code")} required disabled={!!supplier} />
            </Field>
            <Field label="Legal name" htmlFor="sup-name">
              <Input {...bind("name")} required />
            </Field>
            <Field label="Registration / licence no." htmlFor="sup-registration_number">
              <Input {...bind("registration_number")} />
            </Field>
            <Field label="Country" htmlFor="sup-country">
              <CountrySelect {...bind("country")} />
            </Field>
            <Field label="Contact name" htmlFor="sup-contact_name">
              <Input {...bind("contact_name")} />
            </Field>
            <Field label="Email" htmlFor="sup-email">
              <Input type="email" {...bind("email")} />
            </Field>
            <Field label="Phone" htmlFor="sup-phone">
              <Input {...bind("phone")} />
            </Field>
          </div>
          <Field label="Address" htmlFor="sup-address">
            <Textarea {...bind("address")} />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending}>
              {supplier ? "Save" : "Create supplier"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

const ACTION_COPY: Record<Action, { title: string; label: string; optional?: boolean; destructive?: boolean; confirm: string }> = {
  review: { title: "Start qualification review", label: "Comments", optional: true, confirm: "Start review" },
  approve: { title: "Approve supplier", label: "Qualification evidence / comments", optional: true, confirm: "Approve" },
  reject: { title: "Reject supplier", label: "Comments", optional: true, destructive: true, confirm: "Reject" },
  suspend: { title: "Suspend supplier", label: "Reason", destructive: true, confirm: "Suspend" },
  reactivate: { title: "Reactivate supplier", label: "Reason", confirm: "Reactivate" },
  delete: { title: "Deactivate supplier", label: "Reason", destructive: true, confirm: "Deactivate" },
};

const SUCCESS: Record<Action, (name: string) => string> = {
  review: (n) => `${n} is now under qualification review`,
  approve: (n) => `${n} is approved. Purchase orders can now be raised.`,
  reject: (n) => `${n} was rejected`,
  suspend: (n) => `${n} is suspended. No new purchase orders until reactivated.`,
  reactivate: (n) => `${n} is active again`,
  delete: (n) => `${n} was deactivated`,
};

function SuppliersView() {
  const qc = useQueryClient();
  const [f, set, { isFiltered, reset }] = useUrlState(DEFAULTS);
  const [editing, setEditing] = useState<Supplier | null>(null);
  const [creating, setCreating] = useState(false);
  const [pending, setPending] = useState<{ s: Supplier; a: Action } | null>(null);
  const canManage = useCan("supplier.manage");
  const canApprove = useCan("supplier.approve");
  const [deleting, setDeleting] = useState<DeleteTarget[] | null>(null);

  const list = useQuery({
    queryKey: ["suppliers", "list", f],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/suppliers", {
          params: {
            query: clean({
              page: Number(f.page),
              limit: 25,
              search: f.search,
              status: f.status,
              compliance_status: f.compliance_status,
              sort_by: "name",
              sort_order: "asc" as const,
            }),
          },
        }),
      ),
  });

  const sel = useSelection(list.data?.items.map((s) => s.id) ?? []);
  const target = (s: Supplier): DeleteTarget => ({ id: s.id, label: `${s.name} (${s.supplier_code})` });

  async function run(s: Supplier, a: Action, text: string) {
    const path = { params: { path: { supplier_id: s.id } } };
    if (a === "review") await unwrap(api.POST("/api/v1/suppliers/{supplier_id}/review", { ...path, body: { comments: text || null } }));
    if (a === "approve") await unwrap(api.POST("/api/v1/suppliers/{supplier_id}/approve", { ...path, body: { comments: text || null } }));
    if (a === "reject") await unwrap(api.POST("/api/v1/suppliers/{supplier_id}/reject", { ...path, body: { comments: text || null } }));
    if (a === "suspend") await unwrap(api.POST("/api/v1/suppliers/{supplier_id}/suspend", { ...path, body: { reason: text } }));
    if (a === "reactivate") await unwrap(api.POST("/api/v1/suppliers/{supplier_id}/reactivate", { ...path, body: { reason: text } }));
    if (a === "delete")
      await unwrap(api.DELETE("/api/v1/suppliers/{supplier_id}", { params: { path: { supplier_id: s.id }, query: { reason: text } } }));
    toast.success(SUCCESS[a](s.name));
    void qc.invalidateQueries({ queryKey: ["suppliers"] });
    void qc.invalidateQueries({ queryKey: ["lookup", "suppliers"] });
  }

  const cfg = pending ? ACTION_COPY[pending.a] : null;

  return (
    <>
      <PageHeader
        title="Suppliers"
        description="Your approved supplier list. Purchase orders can only be placed with suppliers that are approved and active."
        actions={
          <Can perm="supplier.manage">
            <Button onClick={() => setCreating(true)}>
              <Plus /> New supplier
            </Button>
          </Can>
        }
      />
      <Card>
        <CardHeader>
          <FilterBar isFiltered={isFiltered} onClear={reset}>
            <SearchInput label="Search" placeholder="Search name or code…" value={f.search} onSearch={(v) => set({ search: v })} />
            <FilterSelect
              aria-label="Qualification"
              value={f.compliance_status}
              onChange={(e) => set({ compliance_status: e.target.value })}
            >
              <option value="">Any qualification</option>
              {["PENDING", "UNDER_REVIEW", "APPROVED", "REJECTED"].map((s) => (
                <option key={s} value={s}>
                  {humanize(s)}
                </option>
              ))}
            </FilterSelect>
            <FilterSelect aria-label="Status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
              <option value="">Any status</option>
              <option value="ACTIVE">Active</option>
              <option value="SUSPENDED">Suspended</option>
              <option value="INACTIVE">Inactive</option>
            </FilterSelect>
          </FilterBar>
        </CardHeader>
        <CardContent className="p-0">
          {list.isLoading ? (
            <TableSkeleton />
          ) : list.isError ? (
            <ErrorState error={list.error} onRetry={() => void list.refetch()} />
          ) : !list.data?.items.length ? (
            <EmptyState title="No suppliers" />
          ) : (
            <>
              {canManage && (
                <SelectionBar
                  count={sel.selected.length}
                  noun={sel.selected.length === 1 ? "supplier" : "suppliers"}
                  onClear={sel.clear}
                  onDelete={() => setDeleting(list.data!.items.filter((s) => sel.has(s.id)).map(target))}
                />
              )}
              <Table>
                <THead>
                  <TR>
                    {canManage && (
                      <TH className="w-10">
                        <SelectCheckbox
                          checked={sel.all}
                          indeterminate={sel.some}
                          onChange={sel.toggleAll}
                          label="Select all suppliers on this page"
                        />
                      </TH>
                    )}
                    <TH>Code</TH>
                    <TH>Name</TH>
                    <TH>Country</TH>
                    <TH>Contact</TH>
                    <TH>Qualification</TH>
                    <TH>Status</TH>
                    <TH>Since</TH>
                    <TH />
                  </TR>
                </THead>
                <TBody>
                  {list.data.items.map((s) => {
                    const c = s.compliance_status;
                    const items: [Action, boolean][] = [
                      // A rejected supplier can be re-qualified: it goes back under review.
                      ["review", canApprove && (c === "PENDING" || c === "REJECTED")],
                      ["approve", canApprove && (c === "PENDING" || c === "UNDER_REVIEW")],
                      ["reject", canApprove && (c === "PENDING" || c === "UNDER_REVIEW")],
                      // Suspension is a quality decision (supplier.approve), as the API enforces.
                      ["suspend", canApprove && s.status === "ACTIVE"],
                      ["reactivate", canApprove && (s.status === "SUSPENDED" || s.status === "INACTIVE")],
                    ];
                    const allowed = items.filter(([, ok]) => ok).map(([a]) => a);
                    const canDeactivate = canManage && s.status !== "INACTIVE";
                    const hasActions = canManage || allowed.length > 0;
                    return (
                      <TR key={s.id} className={sel.has(s.id) ? "bg-primary/5" : undefined}>
                        {canManage && (
                          <TD>
                            <SelectCheckbox checked={sel.has(s.id)} onChange={() => sel.toggle(s.id)} label={`Select ${s.name}`} />
                          </TD>
                        )}
                        <TD className="font-mono text-xs">{s.supplier_code}</TD>
                        <TD className="font-medium">{s.name}</TD>
                        <TD className="whitespace-nowrap">{countryName(s.country) || "-"}</TD>
                        <TD className="text-sm">
                          {s.contact_name ?? "-"}
                          {s.email && <span className="block text-xs text-muted-foreground">{s.email}</span>}
                        </TD>
                        <TD>
                          <StatusBadge status={c} />
                        </TD>
                        <TD>
                          <StatusBadge status={s.status} />
                        </TD>
                        <TD className="text-xs text-muted-foreground">{date(s.created_at)}</TD>
                        <TD className="text-right">
                          {hasActions && (
                            <DropdownMenu>
                              <DropdownMenuTrigger asChild>
                                <Button variant="ghost" size="icon" aria-label={`Actions for ${s.name}`}>
                                  <MoreHorizontal />
                                </Button>
                              </DropdownMenuTrigger>
                              <DropdownMenuContent align="end">
                                {canManage && <DropdownMenuItem onSelect={() => setEditing(s)}>Edit details</DropdownMenuItem>}
                                {allowed.map((a) => (
                                  <DropdownMenuItem key={a} onSelect={() => setPending({ s, a })}>
                                    {ACTION_COPY[a].title}
                                  </DropdownMenuItem>
                                ))}
                                {canManage && (
                                  <>
                                    <DropdownMenuSeparator />
                                    {canDeactivate && (
                                      <DropdownMenuItem onSelect={() => setPending({ s, a: "delete" })}>Deactivate</DropdownMenuItem>
                                    )}
                                    <DropdownMenuItem className="text-destructive" onSelect={() => setDeleting([target(s)])}>
                                      Delete…
                                    </DropdownMenuItem>
                                  </>
                                )}
                              </DropdownMenuContent>
                            </DropdownMenu>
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
                onPage={(p) => set({ page: String(p) })}
              />
            </>
          )}
        </CardContent>
      </Card>

      <DeleteDialog
        targets={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        path="/api/v1/suppliers/delete"
        noun={{ one: "supplier", many: "suppliers" }}
        invalidate={[["suppliers"]]}
        onDeleted={sel.clear}
      />
      <SupplierForm supplier={editing} open={creating || !!editing} onOpenChange={(o) => !o && (setCreating(false), setEditing(null))} />
      {pending && cfg && (
        <ReasonDialog
          open
          onOpenChange={(o) => !o && setPending(null)}
          title={`${cfg.title}: ${pending.s.name}`}
          label={cfg.label}
          optional={cfg.optional}
          destructive={cfg.destructive}
          confirmLabel={cfg.confirm}
          onConfirm={(t) => run(pending.s, pending.a, t)}
        />
      )}
    </>
  );
}

export default function SuppliersPage() {
  return (
    <Suspense>
      <SuppliersView />
    </Suspense>
  );
}
