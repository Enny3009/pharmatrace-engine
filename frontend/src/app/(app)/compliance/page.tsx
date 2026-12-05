"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, ShieldCheck } from "lucide-react";
import { Suspense, useEffect, useState } from "react";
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
import { clean, useUrlState, useUsers } from "@/lib/hooks";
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
const RULE_EXAMPLES: Record<string, string> = {
  TEMPERATURE_THRESHOLD: '{ "min": 2, "max": 8 }',
  EXPIRY_WINDOW: '{ "days": 30 }',
  ADJUSTMENT_LIMIT: '{ "max_variance": 10 }',
  SUPPLIER_VERIFICATION: '{ "require_approved": true }',
  LOW_STOCK: '{ "threshold": 100 }',
  QUARANTINE_TRANSFER_BLOCK: "{}",
};
const DEFAULTS = {
  tab: "incidents",
  page: "1",
  status: "",
  severity: "",
  incident_type: "",
};

const SETTING_LABELS: Record<string, string> = {
  tolerance_minutes: "Out of range for (minutes)",
  critical_delta_c: "Critical if outside by (°C)",
  warning_days: "Warn before expiry (days)",
  max_units_without_approval: "Units allowed without approval",
  require_status: "Supplier must be",
  use_product_reorder_level: "Uses product reorder level",
  statuses: "Applies to",
};

/** A rule's settings as readable label/value pairs instead of raw JSON. */
function ruleSettings(config: Record<string, unknown> | null | undefined): [string, string][] {
  return Object.entries(config ?? {}).map(([k, v]) => {
    const value = Array.isArray(v)
      ? v.map((x) => (typeof x === "string" ? humanize(x) : String(x))).join(", ")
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
      const u = users.data?.items.find((x) => x.id === id);
      return u ? `${u.first_name} ${u.last_name}` : shortId(id);
    },
  };
}

/* ---------------------------------------------------------------- incidents */

function NewIncident({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const { users } = useUserName();
  const blank = {
    incident_type: "BATCH_ISSUE" as (typeof INCIDENT_TYPES)[number],
    severity: "MEDIUM" as Severity,
    reference_type: "BATCH",
    reference_id: "",
    description: "",
    assigned_to: "",
  };
  const [form, setForm] = useState(blank);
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
            <Field label="Type" htmlFor="inc-type">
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
            <Field label="Severity" htmlFor="inc-sev">
              <Select id="inc-sev" value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value as Severity })}>
                {SEVERITIES.map((s) => (
                  <option key={s} value={s}>
                    {humanize(s)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Related record type" htmlFor="inc-rt">
              <Select id="inc-rt" value={form.reference_type} onChange={(e) => setForm({ ...form, reference_type: e.target.value })}>
                {[
                  "BATCH",
                  "INVENTORY",
                  "PURCHASE_ORDER",
                  "GOODS_RECEIPT",
                  "SUPPLIER",
                  "TEMPERATURE_EXCURSION",
                  "STORAGE_LOCATION",
                  "OTHER",
                ].map((t) => (
                  <option key={t} value={t}>
                    {humanize(t)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Related record ID" htmlFor="inc-rid" hint="UUID of the batch, PO, etc.">
              <Input
                id="inc-rid"
                value={form.reference_id}
                onChange={(e) => setForm({ ...form, reference_id: e.target.value.trim() })}
                required
                pattern="[0-9a-fA-F-]{36}"
              />
            </Field>
            <Field label="Assign to" htmlFor="inc-as">
              <Select id="inc-as" value={form.assigned_to} onChange={(e) => setForm({ ...form, assigned_to: e.target.value })}>
                <option value="">Unassigned</option>
                {users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.first_name} {u.last_name} ({humanize(u.role.name)})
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
                <Field label="Assign to" htmlFor="ia-user">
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
              <Field label="Resolution: root cause and CAPA" htmlFor="ir-res">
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

function RuleForm({ rule, open, onOpenChange }: { rule: Rule | null; open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({
    name: "",
    description: "",
    rule_type: RULE_TYPES[0]!,
    severity: "MEDIUM" as Severity,
    configuration: RULE_EXAMPLES.TEMPERATURE_THRESHOLD!,
  });
  const [jsonError, setJsonError] = useState<string | null>(null);
  useEffect(() => {
    if (!open) return;
    setJsonError(null);
    setForm(
      rule
        ? {
            name: rule.name,
            description: rule.description ?? "",
            rule_type: rule.rule_type as (typeof RULE_TYPES)[number],
            severity: rule.severity as Severity,
            configuration: JSON.stringify(rule.configuration, null, 2),
          }
        : {
            name: "",
            description: "",
            rule_type: RULE_TYPES[0]!,
            severity: "MEDIUM",
            configuration: RULE_EXAMPLES.TEMPERATURE_THRESHOLD!,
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
            try {
              const parsed = JSON.parse(form.configuration) as unknown;
              if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Configuration must be a JSON object");
              setJsonError(null);
              save.mutate(parsed as Record<string, unknown>);
            } catch (err) {
              setJsonError(err instanceof Error ? err.message : "Invalid JSON");
            }
          }}
        >
          <DialogHeader>
            <DialogTitle>{rule ? "Edit rule" : "New compliance rule"}</DialogTitle>
            <DialogDescription>Rules are evaluated by the compliance worker; violations raise incidents automatically.</DialogDescription>
          </DialogHeader>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Name" htmlFor="r-name">
              <Input id="r-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
            </Field>
            <Field label="Type" htmlFor="r-type">
              <Select
                id="r-type"
                value={form.rule_type}
                disabled={!!rule}
                onChange={(e) => {
                  const t = e.target.value as (typeof RULE_TYPES)[number];
                  setForm({
                    ...form,
                    rule_type: t,
                    configuration: RULE_EXAMPLES[t] ?? "{}",
                  });
                }}
              >
                {RULE_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {humanize(t)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Severity of violations" htmlFor="r-sev">
              <Select id="r-sev" value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value as Severity })}>
                {SEVERITIES.map((s) => (
                  <option key={s} value={s}>
                    {humanize(s)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Description" htmlFor="r-desc">
              <Input id="r-desc" value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </Field>
          </div>
          <Field label="Configuration (JSON)" htmlFor="r-conf" error={jsonError ?? undefined}>
            <Textarea
              id="r-conf"
              rows={5}
              className="font-mono text-xs"
              value={form.configuration}
              onChange={(e) => setForm({ ...form, configuration: e.target.value })}
            />
          </Field>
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
  const remove = useMutation({
    mutationFn: (r: Rule) =>
      unwrap(
        api.DELETE("/api/v1/compliance/rules/{rule_id}", {
          params: { path: { rule_id: r.id } },
        }),
      ),
    onSuccess: () => {
      toast.success("Rule deleted");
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
                  <StatusBadge status={r.severity} />
                </TD>
                <TD>{r.enabled ? <Badge tone="success">On</Badge> : <Badge>Off</Badge>}</TD>
                <TD className="whitespace-nowrap text-right">
                  {canManage && (
                    <>
                      <Button size="sm" variant="ghost" onClick={() => toggle.mutate(r)}>
                        {r.enabled ? "Disable" : "Enable"}
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setForm({ open: true, rule: r })}>
                        Edit
                      </Button>
                      <Button size="sm" variant="ghost" className="text-destructive" onClick={() => remove.mutate(r)}>
                        Delete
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
        description="Quality incidents from report to corrective action (CAPA) and closure, and the rules that raise them automatically."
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
