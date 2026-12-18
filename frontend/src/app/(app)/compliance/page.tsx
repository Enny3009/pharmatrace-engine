"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, ShieldCheck } from "lucide-react";
import { type ChangeEvent, Suspense, useEffect, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/app/shell";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/form-controls";
import { FilterBar, FilterSelect } from "@/components/ui/filter-bar";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/menus";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { Can, useCan } from "@/lib/auth";
import { clean, useLabels, useLocationOptions, useSuppliers, useUrlState, useUsers } from "@/lib/hooks";
import { ago, dateTime, humanize, shortId } from "@/lib/utils";

type Incident = Schemas["ComplianceIncidentRead"];
type Rule = Schemas["ComplianceRuleRead"];
type Severity = Schemas["ComplianceIncidentCreate"]["severity"];
const SEVERITIES: Severity[] = ["LOW", "MEDIUM", "HIGH", "CRITICAL"];
const INCIDENT_TYPES: Schemas["ComplianceIncidentCreate"]["incident_type"][] = [
  "TEMPERATURE_EXCURSION",
  "EXPIRED_PRODUCT",
  "UNAUTHORIZED_ADJUSTMENT",
  "INVENTORY_MISMATCH",
  "MISSING_DOCUMENTATION",
  "UNAPPROVED_SUPPLIER",
  "BATCH_ISSUE",
  "DATA_INTEGRITY",
];
const RULE_TYPES: Schemas["ComplianceRuleCreate"]["rule_type"][] = [
  "TEMPERATURE_THRESHOLD",
  "EXPIRY_WINDOW",
  "ADJUSTMENT_LIMIT",
  "SUPPLIER_VERIFICATION",
  "LOW_STOCK",
  "QUARANTINE_TRANSFER_BLOCK",
];
type RuleType = (typeof RULE_TYPES)[number];
type RuleConfig = Record<string, unknown>;
/** Batch states a transfer rule can block; "PENDING" covers any batch not yet QA-released. */
const BLOCKABLE: [string, string][] = [
  ["QUARANTINED", "Quarantined"],
  ["RECALLED", "Recalled"],
  ["REJECTED", "Rejected"],
  ["EXPIRED", "Expired"],
  ["PENDING", "Not yet QA-released"],
];
/** Starting settings for each kind of rule: the same built-in defaults the server uses. */
const RULE_DEFAULTS: Record<RuleType, RuleConfig> = {
  TEMPERATURE_THRESHOLD: { tolerance_minutes: 15, critical_delta_c: 5 },
  EXPIRY_WINDOW: { warning_days: [90, 60, 30, 7] },
  ADJUSTMENT_LIMIT: { max_units_without_approval: 10 },
  SUPPLIER_VERIFICATION: { require_status: "APPROVED" },
  LOW_STOCK: { use_product_reorder_level: true },
  QUARANTINE_TRANSFER_BLOCK: { statuses: BLOCKABLE.map(([s]) => s) },
};
/** What each kind of rule does, and what happens when it is off. Mirrors app/services/rule_service.py. */
const RULE_EFFECT: Record<RuleType, { on: string; off: string }> = {
  TEMPERATURE_THRESHOLD: {
    on: "Quarantines stock in a location once it has been out of range for the minutes set, or at once if a reading is further out than the critical margin.",
    off: "The built-in limits apply (15 minutes, 5 °C). Cold-chain monitoring itself never stops.",
  },
  EXPIRY_WINDOW: {
    on: "Sends a warning at each number of days before a batch with stock expires.",
    off: "No early warnings. Expired batches are still blocked automatically.",
  },
  ADJUSTMENT_LIMIT: {
    on: "Stock count corrections up to this many units apply at once; bigger ones wait for a second person to approve.",
    off: "The built-in limit applies (10 units).",
  },
  SUPPLIER_VERIFICATION: {
    on: "Purchase orders can only be placed with approved, active suppliers.",
    off: "Cannot be turned off: GMP requires it.",
  },
  LOW_STOCK: {
    on: "Alerts buyers when a product's usable stock falls to its reorder level.",
    off: "No low-stock alerts. The Inventory page still shows low stock.",
  },
  QUARANTINE_TRANSFER_BLOCK: {
    on: "Batches in the ticked states cannot be moved between locations.",
    off: "Held batches can be moved (for example into a quarantine cage) but can still never be issued.",
  },
};
/** Only these rules send alerts, so only they use a severity. */
const ALERT_RULES: RuleType[] = ["EXPIRY_WINDOW", "LOW_STOCK"];
const DEFAULTS = {
  tab: "incidents",
  page: "1",
  status: "",
  severity: "",
  incident_type: "",
};

const SETTING_LABELS: Record<string, string> = {
  tolerance_minutes: "Quarantine after (minutes)",
  critical_delta_c: "Critical if outside by (°C)",
  warning_days: "Warn before expiry (days)",
  max_units_without_approval: "Units allowed without approval",
  require_status: "Supplier must be",
  use_product_reorder_level: "Uses product reorder level",
  statuses: "Applies to",
};

/** A rule's settings as readable label/value pairs instead of raw JSON. */
function ruleSettings(config: Record<string, unknown> | null | undefined): [string, string][] {
  const label = (x: unknown) => (typeof x === "string" ? (BLOCKABLE.find(([s]) => s === x)?.[1] ?? humanize(x)) : String(x));
  return Object.entries(config ?? {}).map(([k, v]) => {
    const value = Array.isArray(v)
      ? v.map(label).join(", ")
      : typeof v === "boolean"
        ? v
          ? "Yes"
          : "No"
        : typeof v === "string"
          ? humanize(v)
          : String(v);
    return [SETTING_LABELS[k] ?? humanize(k), value];
  });
}

function useUserName() {
  const users = useUsers();
  return {
    users: users.data?.items ?? [],
    name: (id: string | null | undefined) => {
      if (!id) return "-";
      const u = users.data?.all.find((x) => x.id === id);
      return u ? `${u.first_name} ${u.last_name}` : shortId(id);
    },
  };
}

/* ---------------------------------------------------------------- incidents */

const RECORD_TYPES = ["BATCH", "PURCHASE_ORDER", "GOODS_RECEIPT", "SUPPLIER", "STORAGE_LOCATION", "TEMPERATURE_EXCURSION"] as const;
type RecordType = (typeof RECORD_TYPES)[number];

/** Records of one kind, by number or name, so an incident is linked by picking rather than pasting an ID. */
function useRecordOptions(type: RecordType) {
  const { locationLabel } = useLabels();
  const suppliers = useSuppliers();
  const query = useQuery({
    queryKey: ["incident-records", type],
    enabled: type !== "SUPPLIER" && type !== "STORAGE_LOCATION",
    queryFn: async (): Promise<{ id: string; label: string }[]> => {
      const q = { params: { query: { limit: 100, sort_order: "desc" as const } } };
      switch (type) {
        case "BATCH":
          return (await unwrap(api.GET("/api/v1/batches", q))).items.map((b) => ({ id: b.id, label: b.batch_number }));
        case "PURCHASE_ORDER":
          return (await unwrap(api.GET("/api/v1/purchase-orders", q))).items.map((p) => ({ id: p.id, label: p.po_number }));
        case "GOODS_RECEIPT":
          return (await unwrap(api.GET("/api/v1/goods-receipts", q))).items.map((r) => ({ id: r.id, label: r.receipt_number }));
        case "TEMPERATURE_EXCURSION":
          return (await unwrap(api.GET("/api/v1/temperature/excursions", q))).items.map((x) => ({
            id: x.id,
            label: `${locationLabel(x.storage_location_id)} · ${dateTime(x.started_at)} · ${humanize(x.severity)}`,
          }));
        default:
          return [];
      }
    },
  });
  const locations = useLocationOptions("all");
  if (type === "SUPPLIER")
    return {
      loading: suppliers.isLoading,
      options: suppliers.data?.items.map((s) => ({ id: s.id, label: `${s.name} (${s.supplier_code})` })) ?? [],
    };
  if (type === "STORAGE_LOCATION") return { loading: false, options: locations.map((l) => ({ id: l.id, label: l.label })) };
  return { loading: query.isLoading, options: query.data ?? [] };
}

function NewIncident({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const { users } = useUserName();
  const blank = {
    incident_type: "BATCH_ISSUE" as (typeof INCIDENT_TYPES)[number],
    severity: "MEDIUM" as Severity,
    reference_type: "BATCH" as RecordType,
    reference_id: "",
    description: "",
    assigned_to: "",
  };
  const [form, setForm] = useState(blank);
  const records = useRecordOptions(form.reference_type);
  useEffect(() => {
    if (open) setForm(blank);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const create = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/compliance/incidents", {
          body: { ...form, assigned_to: form.assigned_to || null },
        }),
      ),
    onSuccess: () => {
      toast.success("Incident raised");
      void qc.invalidateQueries({ queryKey: ["incidents"] });
      onOpenChange(false);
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
            <DialogTitle>Raise compliance incident</DialogTitle>
            <DialogDescription>
              Deviations, data-integrity issues and other GxP events. HIGH and CRITICAL notify compliance officers.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field required label="Type" htmlFor="inc-type">
              <Select
                id="inc-type"
                value={form.incident_type}
                onChange={(e) =>
                  setForm({
                    ...form,
                    incident_type: e.target.value as typeof form.incident_type,
                  })
                }
              >
                {INCIDENT_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {humanize(t)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field required label="Severity" htmlFor="inc-sev">
              <Select id="inc-sev" value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value as Severity })}>
                {SEVERITIES.map((s) => (
                  <option key={s} value={s}>
                    {humanize(s)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field required label="Related record type" htmlFor="inc-rt">
              <Select
                id="inc-rt"
                value={form.reference_type}
                onChange={(e) => setForm({ ...form, reference_type: e.target.value as RecordType, reference_id: "" })}
              >
                {RECORD_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {humanize(t)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Related record" htmlFor="inc-rid">
              <Select id="inc-rid" value={form.reference_id} onChange={(e) => setForm({ ...form, reference_id: e.target.value })} required>
                <option value="">{records.loading ? "Loading…" : records.options.length ? "Select…" : "None found"}</option>
                {records.options.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.label}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Assign to" htmlFor="inc-as">
              <Select id="inc-as" value={form.assigned_to} onChange={(e) => setForm({ ...form, assigned_to: e.target.value })}>
                <option value="">Unassigned</option>
                {users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.first_name} {u.last_name} ({humanize(u.role)})
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <Field label="Description" htmlFor="inc-desc">
            <Textarea
              id="inc-desc"
              rows={4}
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              required
              minLength={10}
            />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={create.isPending}>
              Raise incident
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function IncidentDialog({ incident, onClose }: { incident: Incident | null; onClose: () => void }) {
  const qc = useQueryClient();
  const { users, name } = useUserName();
  const canManage = useCan("compliance.manage");
  const canResolve = useCan("compliance.resolve");
  const [assignee, setAssignee] = useState("");
  const [comments, setComments] = useState("");
  const [resolution, setResolution] = useState("");
  useEffect(() => {
    setAssignee(incident?.assigned_to ?? "");
    setComments("");
    setResolution("");
  }, [incident]);

  const act = useMutation({
    mutationFn: async (kind: "assign" | "resolve" | "close") => {
      const path = { params: { path: { incident_id: incident!.id } } };
      if (kind === "assign")
        return unwrap(
          api.POST("/api/v1/compliance/incidents/{incident_id}/assign", {
            ...path,
            body: { assigned_to: assignee, comments: comments || null },
          }),
        );
      if (kind === "resolve")
        return unwrap(
          api.POST("/api/v1/compliance/incidents/{incident_id}/resolve", {
            ...path,
            body: { resolution_notes: resolution },
          }),
        );
      return unwrap(api.POST("/api/v1/compliance/incidents/{incident_id}/close", path));
    },
    onSuccess: (i) => {
      toast.success(`Incident ${i.status.toLowerCase()}`);
      void qc.invalidateQueries({ queryKey: ["incidents"] });
      onClose();
    },
  });

  const i = incident;
  const live = i && (i.status === "OPEN" || i.status === "ASSIGNED");
  return (
    <Dialog open={!!i} onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide>
        {i && (
          <>
            <DialogHeader>
              <DialogTitle>{humanize(i.incident_type)}</DialogTitle>
              <DialogDescription>
                Raised by {i.reported_by ? name(i.reported_by) : "the system"} {ago(i.created_at)} · {humanize(i.reference_type)}{" "}
                <span className="font-mono">{shortId(i.reference_id)}</span>
              </DialogDescription>
            </DialogHeader>
            <div className="flex gap-2">
              <StatusBadge status={i.severity} />
              <StatusBadge status={i.status} />
              <span className="text-sm text-muted-foreground">assigned to {name(i.assigned_to)}</span>
            </div>
            <p className="whitespace-pre-wrap rounded-md bg-muted p-3 text-sm">{i.description}</p>
            {i.resolution && (
              <div className="rounded-md border p-3 text-sm">
                <p className="mb-1 text-xs font-medium text-muted-foreground">
                  Resolution by {name(i.resolved_by)} · {dateTime(i.resolved_at)}
                </p>
                <p className="whitespace-pre-wrap">{i.resolution}</p>
              </div>
            )}

            {canManage && live && (
              <div className="grid gap-2 border-t pt-4 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
                <Field required label="Assign to" htmlFor="ia-user">
                  <Select id="ia-user" value={assignee} onChange={(e) => setAssignee(e.target.value)}>
                    <option value="">Select…</option>
                    {users.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.first_name} {u.last_name}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="Note" htmlFor="ia-note">
                  <Input id="ia-note" value={comments} onChange={(e) => setComments(e.target.value)} />
                </Field>
                <Button
                  variant="outline"
                  disabled={!assignee}
                  loading={act.isPending && act.variables === "assign"}
                  onClick={() => act.mutate("assign")}
                >
                  Assign
                </Button>
              </div>
            )}
            {canResolve && live && (
              <Field required label="Resolution: root cause and CAPA" htmlFor="ir-res">
                <Textarea id="ir-res" rows={3} value={resolution} onChange={(e) => setResolution(e.target.value)} />
              </Field>
            )}
            <DialogFooter>
              {canResolve && live && (
                <Button
                  disabled={resolution.trim().length < 10}
                  loading={act.isPending && act.variables === "resolve"}
                  onClick={() => act.mutate("resolve")}
                >
                  Resolve
                </Button>
              )}
              {canResolve && i.status === "RESOLVED" && (
                <Button loading={act.isPending} onClick={() => act.mutate("close")}>
                  Close incident
                </Button>
              )}
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function IncidentsTab({ f, set }: { f: typeof DEFAULTS; set: (p: Partial<typeof DEFAULTS>) => void }) {
  const { name } = useUserName();
  const [open, setOpen] = useState<Incident | null>(null);
  const [creating, setCreating] = useState(false);
  const list = useQuery({
    queryKey: ["incidents", "list", f.status, f.severity, f.incident_type, f.page],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/compliance/incidents", {
          params: {
            query: clean({
              page: Number(f.page),
              limit: 25,
              status: f.status,
              severity: f.severity,
              incident_type: f.incident_type,
              sort_by: "created_at",
              sort_order: "desc" as const,
            }),
          },
        }),
      ),
  });

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 pb-3">
        <FilterBar
          isFiltered={Boolean(f.status || f.severity || f.incident_type)}
          onClear={() => set({ status: "", severity: "", incident_type: "" })}
        >
          <FilterSelect aria-label="Status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
            <option value="">Any status</option>
            <option value="OPEN,ASSIGNED">Open or assigned</option>
            {["OPEN", "ASSIGNED", "RESOLVED", "CLOSED"].map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </FilterSelect>
          <FilterSelect aria-label="Severity" value={f.severity} onChange={(e) => set({ severity: e.target.value })}>
            <option value="">Any severity</option>
            {SEVERITIES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </FilterSelect>
          <FilterSelect aria-label="Type" value={f.incident_type} onChange={(e) => set({ incident_type: e.target.value })}>
            <option value="">Any type</option>
            {INCIDENT_TYPES.map((t) => (
              <option key={t} value={t}>
                {humanize(t)}
              </option>
            ))}
          </FilterSelect>
        </FilterBar>
        <Can perm="compliance.manage">
          <Button size="sm" onClick={() => setCreating(true)}>
            <Plus /> Raise incident
          </Button>
        </Can>
      </div>
      {list.isLoading ? (
        <TableSkeleton />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : !list.data?.items.length ? (
        <EmptyState title="No incidents" icon={ShieldCheck} />
      ) : (
        <>
          <Table>
            <THead>
              <TR>
                <TH>Type</TH>
                <TH>Description</TH>
                <TH>Severity</TH>
                <TH>Assigned</TH>
                <TH>Raised</TH>
                <TH>Status</TH>
              </TR>
            </THead>
            <TBody>
              {list.data.items.map((i) => (
                <TR key={i.id} className="cursor-pointer" onClick={() => setOpen(i)}>
                  <TD className="font-medium whitespace-nowrap">{humanize(i.incident_type)}</TD>
                  <TD className="max-w-80 truncate text-sm" title={i.description}>
                    {i.description}
                  </TD>
                  <TD>
                    <StatusBadge status={i.severity} />
                  </TD>
                  <TD className="text-sm">{name(i.assigned_to)}</TD>
                  <TD title={dateTime(i.created_at)}>{ago(i.created_at)}</TD>
                  <TD>
                    <StatusBadge status={i.status} />
                  </TD>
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
      <IncidentDialog incident={open} onClose={() => setOpen(null)} />
      <NewIncident open={creating} onOpenChange={setCreating} />
    </>
  );
}

/* ---------------------------------------------------------------- rules */

/** What is wrong with a rule's settings, in words, or null. */
function configProblem(type: RuleType, c: RuleConfig): string | null {
  const between = (v: unknown, lo: number, hi: number) => typeof v === "number" && Number.isFinite(v) && v >= lo && v <= hi;
  const whole = (v: unknown, lo: number, hi: number) => between(v, lo, hi) && Number.isInteger(v);
  switch (type) {
    case "TEMPERATURE_THRESHOLD":
      if (!whole(c.tolerance_minutes, 1, 1440)) return "Minutes out of range must be a whole number from 1 to 1440.";
      return between(c.critical_delta_c, 0.5, 50) ? null : "The critical margin must be between 0.5 and 50 °C.";
    case "EXPIRY_WINDOW": {
      const days = Array.isArray(c.warning_days) ? (c.warning_days as unknown[]) : [];
      if (!days.length || !days.every((d) => whole(d, 1, 730))) return "Enter whole numbers of days from 1 to 730, for example 90, 60, 30.";
      return new Set(days).size === days.length ? null : "Each number of days can only appear once.";
    }
    case "ADJUSTMENT_LIMIT":
      return between(c.max_units_without_approval, 0, 1_000_000) ? null : "Enter a number of units, 0 or more.";
    case "QUARANTINE_TRANSFER_BLOCK":
      return Array.isArray(c.statuses) && c.statuses.length > 0 ? null : "Pick at least one batch status.";
    default:
      return null;
  }
}

/** Plain form fields for each kind of rule, instead of raw JSON. */
function RuleSettings({ type, value, onChange }: { type: RuleType; value: RuleConfig; onChange: (v: RuleConfig) => void }) {
  const num = (key: string, min = 1, step = "any") => ({
    type: "number" as const,
    min,
    step,
    required: true,
    value: value[key] === undefined || value[key] === null ? "" : String(value[key]),
    onChange: (e: ChangeEvent<HTMLInputElement>) => onChange({ ...value, [key]: e.target.value === "" ? null : Number(e.target.value) }),
  });
  switch (type) {
    case "TEMPERATURE_THRESHOLD":
      return (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Quarantine after out of range for (minutes)" htmlFor="rc-tol" hint="Stock in the location is then quarantined">
            <Input id="rc-tol" {...num("tolerance_minutes", 1, "1")} />
          </Field>
          <Field label="Critical if outside the range by (°C)" htmlFor="rc-delta" hint="Quarantines at once, without waiting">
            <Input id="rc-delta" {...num("critical_delta_c", 0.5)} />
          </Field>
        </div>
      );
    case "EXPIRY_WINDOW": {
      const days = Array.isArray(value.warning_days) ? (value.warning_days as number[]) : [];
      return (
        <Field label="Warn before expiry (days)" htmlFor="rc-days" hint="One or more, separated by commas" required>
          <Input
            id="rc-days"
            defaultValue={days.join(", ")}
            placeholder="90, 60, 30"
            onChange={(e) =>
              onChange({
                ...value,
                warning_days: e.target.value
                  .split(",")
                  .map((x) => x.trim())
                  .filter(Boolean)
                  .map(Number),
              })
            }
          />
        </Field>
      );
    }
    case "ADJUSTMENT_LIMIT":
      return (
        <Field label="Units a count may change without approval" htmlFor="rc-max" hint="Larger differences need a second person">
          <Input id="rc-max" {...num("max_units_without_approval", 0)} />
        </Field>
      );
    case "SUPPLIER_VERIFICATION":
      return (
        <Field label="Purchase orders only to suppliers that are" htmlFor="rc-sup" required>
          <Select
            id="rc-sup"
            value={String(value.require_status ?? "APPROVED")}
            onChange={(e) => onChange({ ...value, require_status: e.target.value })}
          >
            <option value="APPROVED">Approved</option>
          </Select>
        </Field>
      );
    case "LOW_STOCK":
      return (
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-4 accent-[var(--primary)]"
            checked={value.use_product_reorder_level !== false}
            onChange={(e) => onChange({ ...value, use_product_reorder_level: e.target.checked })}
          />
          Alert when usable stock reaches each product&apos;s own reorder level
        </label>
      );
    case "QUARANTINE_TRANSFER_BLOCK": {
      const picked = new Set(Array.isArray(value.statuses) ? (value.statuses as string[]) : []);
      return (
        <div className="grid gap-2">
          <p className="text-sm">Block transfers of batches that are:</p>
          <div className="flex flex-wrap gap-4">
            {BLOCKABLE.map(([s, label]) => (
              <label key={s} className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 accent-[var(--primary)]"
                  checked={picked.has(s)}
                  onChange={(e) => {
                    const next = new Set(picked);
                    if (e.target.checked) next.add(s);
                    else next.delete(s);
                    onChange({ ...value, statuses: BLOCKABLE.map(([x]) => x).filter((x) => next.has(x)) });
                  }}
                />
                {label}
              </label>
            ))}
          </div>
        </div>
      );
    }
    default:
      return null;
  }
}

function RuleForm({ rule, open, onOpenChange }: { rule: Rule | null; open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({
    name: "",
    description: "",
    rule_type: RULE_TYPES[0]! as RuleType,
    severity: "MEDIUM" as Severity,
    configuration: RULE_DEFAULTS.TEMPERATURE_THRESHOLD as RuleConfig,
  });
  const [configError, setConfigError] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setConfigError(null);
    setForm(
      rule
        ? {
            name: rule.name,
            description: rule.description ?? "",
            rule_type: rule.rule_type as RuleType,
            severity: rule.severity as Severity,
            configuration: { ...RULE_DEFAULTS[rule.rule_type as RuleType], ...rule.configuration },
          }
        : {
            name: "",
            description: "",
            rule_type: RULE_TYPES[0]!,
            severity: "MEDIUM",
            configuration: RULE_DEFAULTS.TEMPERATURE_THRESHOLD,
          },
    );
  }, [open, rule]);

  const save = useMutation({
    mutationFn: (configuration: Record<string, unknown>) =>
      rule
        ? unwrap(
            api.PATCH("/api/v1/compliance/rules/{rule_id}", {
              params: { path: { rule_id: rule.id } },
              body: {
                name: form.name,
                description: form.description || null,
                severity: form.severity,
                configuration,
              },
            }),
          )
        : unwrap(
            api.POST("/api/v1/compliance/rules", {
              body: {
                ...form,
                description: form.description || null,
                configuration,
                enabled: true,
              },
            }),
          ),
    onSuccess: () => {
      toast.success(rule ? "Rule updated" : "Rule created");
      void qc.invalidateQueries({ queryKey: ["rules"] });
      onOpenChange(false);
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent wide>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            const problem = configProblem(form.rule_type, form.configuration);
            setConfigError(problem);
            if (!problem) save.mutate(form.configuration);
          }}
        >
          <DialogHeader>
            <DialogTitle>{rule ? "Edit rule" : "New compliance rule"}</DialogTitle>
            <DialogDescription>
              Rules set the limits the system&apos;s own checks use. Only one rule of each type can be on at a time.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Name" htmlFor="r-name">
              <Input id="r-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
            </Field>
            <Field required label="Type" htmlFor="r-type">
              <Select
                id="r-type"
                value={form.rule_type}
                disabled={!!rule}
                onChange={(e) => {
                  const t = e.target.value as RuleType;
                  setConfigError(null);
                  setForm({ ...form, rule_type: t, configuration: RULE_DEFAULTS[t] });
                }}
              >
                {RULE_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {humanize(t)}
                  </option>
                ))}
              </Select>
            </Field>
            {ALERT_RULES.includes(form.rule_type) && (
              <Field required label="Alert severity" htmlFor="r-sev" hint="How urgent the alerts this rule sends are">
                <Select id="r-sev" value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value as Severity })}>
                  {SEVERITIES.map((s) => (
                    <option key={s} value={s}>
                      {humanize(s)}
                    </option>
                  ))}
                </Select>
              </Field>
            )}
            <Field label="Description" htmlFor="r-desc" className={ALERT_RULES.includes(form.rule_type) ? undefined : "sm:col-span-2"}>
              <Input id="r-desc" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </Field>
          </div>
          <div className="grid gap-1 rounded-lg bg-muted/50 p-3 text-sm">
            <p>{RULE_EFFECT[form.rule_type].on}</p>
            <p className="text-muted-foreground">
              <span className="font-medium">When off:</span> {RULE_EFFECT[form.rule_type].off}
            </p>
          </div>
          <fieldset className="grid gap-3 rounded-lg border p-4">
            <legend className="px-1 text-sm font-medium">Settings</legend>
            <RuleSettings
              type={form.rule_type}
              value={form.configuration}
              onChange={(configuration) => setForm({ ...form, configuration })}
            />
            {configError && (
              <p role="alert" className="text-xs text-destructive">
                {configError}
              </p>
            )}
          </fieldset>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending}>
              Save rule
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function RulesTab() {
  const qc = useQueryClient();
  const canManage = useCan("compliance.rules.manage");
  const [form, setForm] = useState<{ open: boolean; rule: Rule | null }>({
    open: false,
    rule: null,
  });
  const rules = useQuery({
    queryKey: ["rules"],
    queryFn: () => unwrap(api.GET("/api/v1/compliance/rules")),
  });
  const toggle = useMutation({
    mutationFn: (r: Rule) =>
      r.enabled
        ? unwrap(
            api.POST("/api/v1/compliance/rules/{rule_id}/disable", {
              params: { path: { rule_id: r.id } },
            }),
          )
        : unwrap(
            api.POST("/api/v1/compliance/rules/{rule_id}/enable", {
              params: { path: { rule_id: r.id } },
            }),
          ),
    onSuccess: (r) => {
      toast.success(`${r.name} turned ${r.enabled ? "on" : "off"}`);
      void qc.invalidateQueries({ queryKey: ["rules"] });
    },
  });

  return (
    <>
      {canManage && (
        <div className="flex justify-end px-5 pb-3">
          <Button size="sm" onClick={() => setForm({ open: true, rule: null })}>
            <Plus /> New rule
          </Button>
        </div>
      )}
      {rules.isLoading ? (
        <TableSkeleton />
      ) : rules.isError ? (
        <ErrorState error={rules.error} />
      ) : !rules.data?.length ? (
        <EmptyState title="No rules configured" />
      ) : (
        <Table>
          <THead>
            <TR>
              <TH>Rule</TH>
              <TH>Type</TH>
              <TH>Configuration</TH>
              <TH>Severity</TH>
              <TH>State</TH>
              <TH />
            </TR>
          </THead>
          <TBody>
            {rules.data.map((r) => (
              <TR key={r.id}>
                <TD>
                  <span className="font-medium">{r.name}</span>
                  {r.description && <span className="block text-xs text-muted-foreground">{r.description}</span>}
                </TD>
                <TD className="text-sm">{humanize(r.rule_type)}</TD>
                <TD className="max-w-72 text-xs">
                  {ruleSettings(r.configuration).map(([k, v]) => (
                    <span key={k} className="block">
                      <span className="text-muted-foreground">{k}:</span> {v}
                    </span>
                  ))}
                </TD>
                <TD>
                  {ALERT_RULES.includes(r.rule_type as RuleType) ? (
                    <StatusBadge status={r.severity} />
                  ) : (
                    <span className="text-muted-foreground" title="This rule sends no alerts, so it has no severity">
                      —
                    </span>
                  )}
                </TD>
                <TD className="max-w-64">
                  {r.rule_type === "SUPPLIER_VERIFICATION" && r.enabled ? (
                    <Badge tone="success" title={RULE_EFFECT.SUPPLIER_VERIFICATION.off}>
                      Always on
                    </Badge>
                  ) : r.enabled ? (
                    <Badge tone="success">On</Badge>
                  ) : (
                    <>
                      <Badge>Off</Badge>
                      <span className="mt-1 block text-xs text-muted-foreground">
                        When off: {RULE_EFFECT[r.rule_type as RuleType]?.off}
                      </span>
                    </>
                  )}
                </TD>
                <TD className="whitespace-nowrap text-right">
                  {canManage && (
                    <>
                      {!(r.rule_type === "SUPPLIER_VERIFICATION" && r.enabled) && (
                        <Button
                          size="sm"
                          variant="ghost"
                          loading={toggle.isPending && toggle.variables?.id === r.id}
                          onClick={() => toggle.mutate(r)}
                        >
                          {r.enabled ? "Turn off" : "Turn on"}
                        </Button>
                      )}
                      <Button size="sm" variant="ghost" onClick={() => setForm({ open: true, rule: r })}>
                        Edit
                      </Button>
                    </>
                  )}
                </TD>
              </TR>
            ))}
          </TBody>
        </Table>
      )}
      <RuleForm rule={form.rule} open={form.open} onOpenChange={(o) => setForm((s) => ({ ...s, open: o }))} />
    </>
  );
}

function ComplianceView() {
  const [f, set] = useUrlState(DEFAULTS);
  return (
    <>
      <PageHeader
        title="Compliance"
        description="Quality incidents from report to corrective action (CAPA) and closure, and the rules that set the limits of the system's checks."
      />
      <Card>
        <CardHeader>
          <Tabs value={f.tab} onValueChange={(v) => set({ tab: v })}>
            <TabsList>
              <TabsTrigger value="incidents">Incidents</TabsTrigger>
              <TabsTrigger value="rules">Rules</TabsTrigger>
            </TabsList>
          </Tabs>
        </CardHeader>
        <CardContent className="p-0">{f.tab === "incidents" ? <IncidentsTab f={f} set={set} /> : <RulesTab />}</CardContent>
      </Card>
    </>
  );
}

export default function CompliancePage() {
  return (
    <Suspense>
      <ComplianceView />
    </Suspense>
  );
}
