"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ExternalLink, MessageSquare, X } from "lucide-react";
import Link from "next/link";
import { Suspense, useEffect, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/app/shell";
import { StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Textarea } from "@/components/ui/form-controls";
import { FilterBar, FilterSelect } from "@/components/ui/filter-bar";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/menus";
import { EmptyState, ErrorState, Pagination, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { errorText } from "@/lib/errors";
import { useCan, useMe } from "@/lib/auth";
import { clean, useUrlState, useUsers } from "@/lib/hooks";
import { ago, dateTime, humanize, shortId } from "@/lib/utils";

type Approval = Schemas["ApprovalRequestRead"];
const DEFAULTS = {
  view: "mine",
  page: "1",
  status: "PENDING",
  request_type: "",
};

/** Where the thing being approved lives in the UI. */
function referenceHref(type: string, id: string): string | null {
  switch (type) {
    case "PURCHASE_ORDER":
      return `/purchase-orders/${id}`;
    case "INVENTORY_ADJUSTMENT":
      return `/transfers?tab=adjustments&highlight=${id}`;
    case "STOCK_TRANSFER":
      return `/transfers?highlight=${id}`;
    case "BATCH":
      return `/batches/${id}`;
    case "GOODS_RECEIPT":
      return `/receiving/${id}`;
    default:
      return null;
  }
}

/** The permission needed to decide each kind of request (mirrors the backend). */
const DECIDE_PERMISSION: Record<string, [string, string]> = {
  PURCHASE_ORDER: ["purchase_order.approve", "purchase orders"],
  INVENTORY_ADJUSTMENT: ["inventory.adjust.approve", "stock adjustments"],
  STOCK_TRANSFER: ["inventory.transfer.approve", "stock transfers"],
  BATCH_RELEASE: ["batch.release", "batch releases"],
  SUPPLIER_APPROVAL: ["supplier.approve", "suppliers"],
};

function ApprovalDialog({ approval, onClose }: { approval: Approval | null; onClose: () => void }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const users = useUsers();
  const [typePermission, typeNoun] = DECIDE_PERMISSION[approval?.request_type ?? ""] ?? ["approval.decide", "this kind of request"];
  const canDecideAny = useCan("approval.decide");
  const canDecideType = useCan(typePermission);
  const canDecide = canDecideAny && canDecideType;
  const [comment, setComment] = useState("");
  const [decisionNote, setDecisionNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setComment("");
    setDecisionNote("");
    setError(null);
  }, [approval]);

  const userName = (id: string | null) => {
    if (!id) return "-";
    const u = users.data?.all.find((x) => x.id === id);
    return u ? `${u.first_name} ${u.last_name}` : shortId(id);
  };

  const comments = useQuery({
    queryKey: ["approvals", approval?.id, "comments"],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/approvals/{id}/comments", {
          params: { path: { id: approval!.id } },
        }),
      ),
    enabled: !!approval,
  });

  const addComment = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/approvals/{id}/comment", {
          params: { path: { id: approval!.id } },
          body: { body: comment },
        }),
      ),
    onSuccess: () => {
      setComment("");
      void comments.refetch();
    },
  });

  const decide = useMutation({
    meta: { silent: true },
    mutationFn: (kind: "approve" | "reject") =>
      kind === "approve"
        ? unwrap(
            api.POST("/api/v1/approvals/{id}/approve", {
              params: { path: { id: approval!.id } },
              body: { comments: decisionNote },
            }),
          )
        : unwrap(
            api.POST("/api/v1/approvals/{id}/reject", {
              params: { path: { id: approval!.id } },
              body: { comments: decisionNote },
            }),
          ),
    onSuccess: (a) => {
      toast.success(`Request ${a.status.toLowerCase()}`);
      for (const k of ["approvals", "purchase-orders", "inventory", "transfers", "adjustments"])
        void qc.invalidateQueries({ queryKey: [k] });
      onClose();
    },
    onError: (e) => setError(errorText(e)),
  });

  const isRequester = approval && me && approval.requested_by === me.id;
  const href = approval ? referenceHref(approval.reference_type, approval.reference_id) : null;

  return (
    <Dialog open={!!approval} onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide>
        {approval && (
          <>
            <DialogHeader>
              <DialogTitle>{humanize(approval.request_type)} approval</DialogTitle>
              <DialogDescription>
                Requested by {userName(approval.requested_by)} {ago(approval.requested_at)} · assigned to {userName(approval.assigned_to)}
              </DialogDescription>
            </DialogHeader>
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <StatusBadge status={approval.status} />
              <span className="text-sm text-muted-foreground">{approval.reference_label ?? shortId(approval.reference_id)}</span>
              {href && (
                <Link href={href} className="inline-flex items-center gap-1 text-primary hover:underline">
                  Open record <ExternalLink className="size-3.5" />
                </Link>
              )}
            </div>
            {approval.comments && <p className="rounded-md bg-muted p-3 text-sm whitespace-pre-wrap">{approval.comments}</p>}

            <div className="grid gap-2">
              <h3 className="flex items-center gap-1.5 text-sm font-medium">
                <MessageSquare className="size-4" /> Discussion
              </h3>
              <div className="grid max-h-56 gap-2 overflow-y-auto">
                {comments.data?.length ? (
                  comments.data.map((c) => (
                    <div key={c.id} className="rounded-md border p-2.5 text-sm">
                      <div className="mb-1 text-xs text-muted-foreground">
                        {userName(c.user_id)} · {dateTime(c.created_at)}
                      </div>
                      <p className="whitespace-pre-wrap">{c.body}</p>
                    </div>
                  ))
                ) : (
                  <p className="text-sm text-muted-foreground">No comments yet.</p>
                )}
              </div>
              <form
                className="flex gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (comment.trim()) addComment.mutate();
                }}
              >
                <Textarea
                  aria-label="Add a comment"
                  rows={2}
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  placeholder="Ask a question or add context…"
                />
                <Button type="submit" variant="outline" loading={addComment.isPending} disabled={!comment.trim()}>
                  Post
                </Button>
              </form>
            </div>

            {approval.status === "PENDING" && canDecideAny && !canDecideType && (
              <p role="note" className="border-t pt-4 text-sm text-muted-foreground">
                Your role can&apos;t approve or reject {typeNoun}. Someone whose role can will decide this request.
              </p>
            )}
            {approval.status === "PENDING" && canDecide && (
              <div className="grid gap-3 border-t pt-4">
                {isRequester ? (
                  <p className="text-sm text-muted-foreground">
                    You raised this request, so another person must decide it (separation of duties).
                  </p>
                ) : (
                  <Field required label="Decision comments" htmlFor="ap-note" hint="Stored with your decision in the audit trail.">
                    <Textarea id="ap-note" value={decisionNote} onChange={(e) => setDecisionNote(e.target.value)} />
                  </Field>
                )}
                {error && (
                  <p role="alert" className="text-sm text-destructive">
                    {error}
                  </p>
                )}
                <DialogFooter>
                  <Button
                    variant="outline"
                    disabled={!!isRequester || decisionNote.trim().length < 3}
                    loading={decide.isPending && decide.variables === "reject"}
                    onClick={() => decide.mutate("reject")}
                  >
                    <X /> Reject
                  </Button>
                  <Button
                    disabled={!!isRequester || decisionNote.trim().length < 3}
                    loading={decide.isPending && decide.variables === "approve"}
                    onClick={() => decide.mutate("approve")}
                  >
                    <Check /> Approve
                  </Button>
                </DialogFooter>
              </div>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function ApprovalsView() {
  const [f, set] = useUrlState(DEFAULTS);
  const [open, setOpen] = useState<Approval | null>(null);
  const users = useUsers();
  const userName = (id: string) => {
    const u = users.data?.all.find((x) => x.id === id);
    return u ? `${u.first_name} ${u.last_name}` : shortId(id);
  };

  const list = useQuery({
    queryKey: ["approvals", "list", f],
    queryFn: () =>
      f.view === "mine"
        ? unwrap(
            api.GET("/api/v1/approvals/pending", {
              params: { query: { page: Number(f.page), limit: 25 } },
            }),
          )
        : unwrap(
            api.GET("/api/v1/approvals", {
              params: {
                query: clean({
                  page: Number(f.page),
                  limit: 25,
                  status: f.status,
                  request_type: f.request_type,
                }),
              },
            }),
          ),
  });

  return (
    <>
      <PageHeader title="Approvals" description="Purchase orders, stock transfers and stock count adjustments waiting for a decision." />
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
          <Tabs value={f.view} onValueChange={(v) => set({ view: v })}>
            <TabsList>
              <TabsTrigger value="mine">Waiting on me</TabsTrigger>
              <TabsTrigger value="all">All requests</TabsTrigger>
            </TabsList>
          </Tabs>
          {f.view === "all" && (
            <FilterBar
              isFiltered={f.status !== "PENDING" || Boolean(f.request_type)}
              onClear={() => set({ status: "PENDING", request_type: "" })}
            >
              <FilterSelect aria-label="Status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
                <option value="">Any status</option>
                <option value="PENDING">Pending</option>
                <option value="APPROVED">Approved</option>
                <option value="REJECTED">Rejected</option>
                <option value="CANCELLED">Cancelled</option>
              </FilterSelect>
              <FilterSelect aria-label="Type" value={f.request_type} onChange={(e) => set({ request_type: e.target.value })}>
                <option value="">Any type</option>
                <option value="PURCHASE_ORDER">Purchase order</option>
                <option value="STOCK_TRANSFER">Stock transfer</option>
                <option value="INVENTORY_ADJUSTMENT">Inventory adjustment</option>
              </FilterSelect>
            </FilterBar>
          )}
        </CardHeader>
        <CardContent className="p-0">
          {list.isLoading ? (
            <TableSkeleton />
          ) : list.isError ? (
            <ErrorState error={list.error} onRetry={() => void list.refetch()} />
          ) : !list.data?.items.length ? (
            <EmptyState
              title={f.view === "mine" ? "Nothing waiting on you" : "No approval requests"}
              description={
                f.view === "mine"
                  ? "Requests you are allowed to decide appear here. Your own requests never do: another person must decide them."
                  : undefined
              }
            />
          ) : (
            <>
              <Table>
                <THead>
                  <TR>
                    <TH>Type</TH>
                    <TH>Reference</TH>
                    <TH>Requested by</TH>
                    <TH>Requested</TH>
                    <TH>Status</TH>
                    <TH />
                  </TR>
                </THead>
                <TBody>
                  {list.data.items.map((a) => (
                    <TR key={a.id} className="cursor-pointer" onClick={() => setOpen(a)}>
                      <TD className="font-medium">{humanize(a.request_type)}</TD>
                      <TD className="whitespace-nowrap text-sm">{a.reference_label ?? shortId(a.reference_id)}</TD>
                      <TD>{userName(a.requested_by)}</TD>
                      <TD title={dateTime(a.requested_at)}>{ago(a.requested_at)}</TD>
                      <TD>
                        <StatusBadge status={a.status} />
                      </TD>
                      <TD className="text-right">
                        <Button variant="ghost" size="sm">
                          Review
                        </Button>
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
        </CardContent>
      </Card>
      <ApprovalDialog approval={open} onClose={() => setOpen(null)} />
    </>
  );
}

export default function ApprovalsPage() {
  return (
    <Suspense>
      <ApprovalsView />
    </Suspense>
  );
}
