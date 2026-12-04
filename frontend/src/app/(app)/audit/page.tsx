"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, Link2, ShieldAlert, ShieldCheck } from "lucide-react";
import { Fragment, Suspense, useState } from "react";

import { PageHeader } from "@/components/app/shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Input } from "@/components/ui/form-controls";
import { FilterBar, FilterSelect, SearchInput } from "@/components/ui/filter-bar";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { Can } from "@/lib/auth";
import { clean, useUrlState, useUsers } from "@/lib/hooks";
import { cn, dateTime, humanize, shortId } from "@/lib/utils";

type Entry = Schemas["AuditLedgerRead"];
const DEFAULTS = {
  page: "1",
  entity_type: "",
  entity_id: "",
  action: "",
  user_id: "",
  request_id: "",
  date_from: "",
  date_to: "",
};

const ENTITY_TYPES = [
  "API_KEY",
  "APPROVAL_REQUEST",
  "BATCH",
  "COMPLIANCE_INCIDENT",
  "GOODS_RECEIPT",
  "INSPECTION",
  "INVENTORY",
  "INVENTORY_ADJUSTMENT",
  "ORGANIZATION",
  "PRODUCT",
  "PRODUCT_CATEGORY",
  "PURCHASE_ORDER",
  "REPORT_EXPORT",
  "ROLE",
  "STORAGE_LOCATION",
  "SUPPLIER",
  "TEMPERATURE_DEVICE",
  "TEMPERATURE_EXCURSION",
  "TRANSFER",
  "USER",
  "WAREHOUSE",
];

function fmt(v: unknown): string {
  if (v === null || v === undefined) return "∅";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

/** Field-level before/after view of one ledger entry. */
function Diff({ entry }: { entry: Entry }) {
  const keys = [...new Set([...Object.keys(entry.old_values ?? {}), ...Object.keys(entry.new_values ?? {})])].sort();
  return (
    <div className="grid gap-3 bg-muted/40 p-4 text-xs">
      {keys.length > 0 && (
        <table className="w-full max-w-3xl">
          <thead>
            <tr className="text-left text-muted-foreground">
              <th className="py-1 pr-4 font-medium">Field</th>
              <th className="py-1 pr-4 font-medium">Before</th>
              <th className="py-1 font-medium">After</th>
            </tr>
          </thead>
          <tbody className="font-mono">
            {keys.map((k) => {
              const before = entry.old_values?.[k];
              const after = entry.new_values?.[k];
              const changed = fmt(before) !== fmt(after);
              return (
                <tr key={k} className="align-top">
                  <td className="py-1 pr-4">{k}</td>
                  <td
                    className={cn(
                      "break-all py-1 pr-4",
                      changed && entry.old_values && "text-destructive line-through decoration-destructive/40",
                    )}
                  >
                    {entry.old_values ? fmt(before) : ""}
                  </td>
                  <td className={cn("break-all py-1", changed && "text-success")}>{fmt(after)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      <dl className="grid gap-x-4 gap-y-1 font-mono text-[11px] text-muted-foreground sm:grid-cols-[max-content_1fr]">
        <dt>previous_hash</dt>
        <dd className="break-all">{entry.previous_hash}</dd>
        <dt>current_hash</dt>
        <dd className="break-all text-foreground">{entry.current_hash}</dd>
        {entry.request_id && (
          <>
            <dt>request_id</dt>
            <dd>{entry.request_id}</dd>
          </>
        )}
        {entry.ip_address && (
          <>
            <dt>client</dt>
            <dd className="break-all">
              {entry.ip_address} · {entry.user_agent}
            </dd>
          </>
        )}
      </dl>
    </div>
  );
}

function VerifyButton() {
  const verify = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/audit-ledger/verify-integrity")),
  });
  const r = verify.data;
  return (
    <div className="flex flex-wrap items-center gap-3">
      {r &&
        (r.verified ? (
          <Badge tone="success" className="gap-1">
            <ShieldCheck className="size-3.5" /> Chain intact · {(r.total_records_verified ?? r.verified_rows ?? 0).toLocaleString()}{" "}
            records
          </Badge>
        ) : (
          <Badge tone="danger" className="gap-1">
            <ShieldAlert className="size-3.5" /> Tampering detected at row {r.tampered_row_id} {r.error ? `(${r.error})` : ""}
          </Badge>
        ))}
      <Button variant="outline" onClick={() => verify.mutate()} loading={verify.isPending}>
        <Link2 /> Verify hash chain
      </Button>
    </div>
  );
}

function AuditView() {
  const [f, set, { isFiltered, reset }] = useUrlState(DEFAULTS);
  const [open, setOpen] = useState<number | null>(null);
  const users = useUsers();
  const userName = (id: string | null) => {
    if (!id) return <span className="text-muted-foreground">system</span>;
    const u = users.data?.items.find((x) => x.id === id);
    return u ? `${u.first_name} ${u.last_name}` : shortId(id);
  };

  const list = useQuery({
    queryKey: ["audit", f],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/audit-ledger", {
          params: {
            query: clean({
              page: Number(f.page),
              limit: 50,
              entity_type: f.entity_type,
              entity_id: f.entity_id,
              action: f.action,
              user_id: f.user_id,
              request_id: f.request_id,
              date_from: f.date_from ? new Date(f.date_from).toISOString() : "",
              date_to: f.date_to ? new Date(`${f.date_to}T23:59:59`).toISOString() : "",
              sort_by: "id",
              sort_order: "desc" as const,
            }),
          },
        }),
      ),
  });

  return (
    <>
      <PageHeader
        title="Audit trail"
        description="Append-only, SHA-256 hash-chained record of every change (21 CFR Part 11 §11.10(e)). Entries cannot be edited or deleted."
        actions={
          <Can perm="audit.verify">
            <VerifyButton />
          </Can>
        }
      />
      <Card>
        <CardHeader>
          <FilterBar isFiltered={isFiltered} onClear={reset}>
            <FilterSelect aria-label="Entity type" value={f.entity_type} onChange={(e) => set({ entity_type: e.target.value })}>
              <option value="">All entity types</option>
              {ENTITY_TYPES.map((t) => (
                <option key={t} value={t}>
                  {humanize(t)}
                </option>
              ))}
            </FilterSelect>
            <SearchInput label="Entity ID" placeholder="Entity ID (UUID)…" value={f.entity_id} onSearch={(v) => set({ entity_id: v })} />
            <SearchInput label="Action" placeholder="Action, e.g. batch.released" value={f.action} onSearch={(v) => set({ action: v })} />
            <FilterSelect aria-label="User" value={f.user_id} onChange={(e) => set({ user_id: e.target.value })}>
              <option value="">Any user</option>
              {users.data?.items.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.first_name} {u.last_name}
                </option>
              ))}
            </FilterSelect>
            <SearchInput label="Request ID" placeholder="Request ID…" value={f.request_id} onSearch={(v) => set({ request_id: v })} />
            <Input
              aria-label="From date"
              title="From date"
              type="date"
              className="w-full sm:w-40"
              value={f.date_from}
              onChange={(e) => set({ date_from: e.target.value })}
            />
            <Input
              aria-label="To date"
              title="To date"
              type="date"
              className="w-full sm:w-40"
              value={f.date_to}
              onChange={(e) => set({ date_to: e.target.value })}
            />
          </FilterBar>
        </CardHeader>
        <CardContent className="p-0">
          {list.isLoading ? (
            <TableSkeleton rows={10} />
          ) : list.isError ? (
            <ErrorState error={list.error} onRetry={() => void list.refetch()} />
          ) : !list.data?.items.length ? (
            <EmptyState title="No matching entries" />
          ) : (
            <>
              <Table>
                <THead>
                  <TR>
                    <TH className="w-8" />
                    <TH>#</TH>
                    <TH>When</TH>
                    <TH>Action</TH>
                    <TH>Entity</TH>
                    <TH>User</TH>
                    <TH>Hash</TH>
                  </TR>
                </THead>
                <TBody>
                  {list.data.items.map((e) => (
                    <Fragment key={e.id}>
                      <TR className="cursor-pointer" onClick={() => setOpen(open === e.id ? null : e.id)} aria-expanded={open === e.id}>
                        <TD>{open === e.id ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}</TD>
                        <TD className="tabular text-xs text-muted-foreground">{e.id}</TD>
                        <TD className="whitespace-nowrap text-sm">{dateTime(e.created_at)}</TD>
                        <TD>
                          <code className="rounded bg-muted px-1.5 py-0.5 text-xs">{e.action}</code>
                        </TD>
                        <TD className="text-xs">
                          <button
                            type="button"
                            className="text-left hover:underline"
                            title="Show this entity's full history"
                            onClick={(ev) => {
                              ev.stopPropagation();
                              set({
                                entity_type: e.entity_type,
                                entity_id: e.entity_id,
                              });
                            }}
                          >
                            {e.entity_type} <span className="font-mono text-muted-foreground">{shortId(e.entity_id)}</span>
                          </button>
                        </TD>
                        <TD className="text-sm">{userName(e.user_id)}</TD>
                        <TD className="font-mono text-xs text-muted-foreground">{e.current_hash.slice(0, 12)}…</TD>
                      </TR>
                      {open === e.id && (
                        <tr>
                          <td colSpan={7} className="border-b p-0">
                            <Diff entry={e} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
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
    </>
  );
}

export default function AuditPage() {
  return (
    <Suspense>
      <AuditView />
    </Suspense>
  );
}
