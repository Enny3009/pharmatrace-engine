"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Ban, BadgeCheck, FileDown, Lock, LockOpen, ShieldOff, Undo2 } from "lucide-react";
import Link from "next/link";
import { use, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { toast } from "sonner";

import { type SignaturePayload, SignatureDialog } from "@/components/app/dialogs";
import { PageHeader } from "@/components/app/shell";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/menus";
import { EmptyState, ErrorState, Skeleton, TBody, TD, TH, THead, TR, Table } from "@/components/ui/table";
import { api, openPdf, unwrap } from "@/lib/api/client";
import { toastError } from "@/lib/errors";
import { useCan } from "@/lib/auth";
import { useLabels } from "@/lib/hooks";
import { date, dateTime, daysUntil, humanize, qty, shortId } from "@/lib/utils";

type SignedAction = "release" | "quarantine" | "lift" | "recall" | "reject";

const ACTIONS: Record<SignedAction, { title: string; description: string; meanings: string[]; confirm: string; destructive?: boolean }> = {
  release: {
    title: "Final batch release",
    description: "Releases the batch for use. You cannot release a batch you received or inspected (separation of duties).",
    meanings: ["FINAL_RELEASE", "QC_APPROVED"],
    confirm: "Sign release",
  },
  quarantine: {
    title: "Place on quarantine hold",
    description: "Blocks all issuing and transfers of this batch and holds its stock until the hold is lifted.",
    meanings: ["QUARANTINE_HOLD"],
    confirm: "Sign hold",
    destructive: true,
  },
  lift: {
    title: "Lift quarantine hold",
    description: "Returns the batch to PENDING. It must be released again with a new signature before use.",
    meanings: ["QUARANTINE_RELEASE", "VERIFIED"],
    confirm: "Sign",
  },
  recall: {
    title: "Recall batch",
    description: "Permanent. Blocks the batch everywhere and notifies everyone who can issue stock.",
    meanings: ["RECALL"],
    confirm: "Sign recall",
    destructive: true,
  },
  reject: {
    title: "Reject batch",
    description: "Permanent. The batch can never be released.",
    meanings: ["REJECTION"],
    confirm: "Sign rejection",
    destructive: true,
  },
};

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-4 border-b py-2 text-sm last:border-0">
      <span className="text-muted-foreground">{label}</span>
      <span className="text-right">{children}</span>
    </div>
  );
}

const MOVEMENT_LABELS: Record<string, string> = {
  RECEIPT: "Received",
  ISSUE: "Issued",
  TRANSFER: "Transferred",
  ADJUSTMENT: "Count adjustments",
  RETURN: "Returned",
  DAMAGE: "Damaged",
  EXPIRY: "Expired",
  QUARANTINE: "Put in quarantine",
  RELEASE: "Released from quarantine",
  RECALL: "Recalled",
  WRITE_OFF: "Written off",
}

export default function BatchDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const { productLabel } = useLabels();
  const [action, setAction] = useState<SignedAction | null>(null);
  const canRelease = useCan("batch.release");
  const canQuarantine = useCan("batch.quarantine");
  const canRecall = useCan("batch.recall");

  const batch = useQuery({
    queryKey: ["batches", id],
    queryFn: () => unwrap(api.GET("/api/v1/batches/{id}", { params: { path: { id } } })),
  });
  const genealogy = useQuery({
    queryKey: ["batches", id, "genealogy"],
    queryFn: () => unwrap(api.GET("/api/v1/batches/{id}/genealogy", { params: { path: { id } } })),
  });
  const temperature = useQuery({
    queryKey: ["batches", id, "temperature"],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/batches/{id}/temperature", {
          params: { path: { id }, query: { limit: 100, sort_by: "recorded_at", sort_order: "desc" } },
        }),
      ),
  });
  const certificate = useQuery({
    queryKey: ["certificates", id],
    queryFn: () => unwrap(api.GET("/api/v1/certificates/{batch_id}", { params: { path: { batch_id: id } } })),
  });

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ["batches"] });
    void qc.invalidateQueries({ queryKey: ["certificates", id] });
    void qc.invalidateQueries({ queryKey: ["inventory"] });
  };

  const sign = useMutation({
    meta: { silent: true }, // the signature dialog shows errors inline
    mutationFn: async ({ kind, p }: { kind: SignedAction; p: SignaturePayload }) => {
      const path = { params: { path: { id } } };
      switch (kind) {
        case "release":
          return unwrap(
            api.POST("/api/v1/batches/{id}/release", {
              ...path,
              body: {
                reauth_password: p.reauth_password,
                signature_meaning: p.signature_meaning as "FINAL_RELEASE",
                release_notes: p.reason,
              },
            }),
          );
        case "quarantine":
          return unwrap(api.POST("/api/v1/batches/{id}/quarantine", { ...path, body: p as never }));
        case "lift":
          return unwrap(api.POST("/api/v1/batches/{id}/lift-quarantine", { ...path, body: p as never }));
        case "recall":
          return unwrap(api.POST("/api/v1/batches/{id}/recall", { ...path, body: p as never }));
        case "reject":
          return unwrap(api.POST("/api/v1/batches/{id}/reject", { ...path, body: p as never }));
      }
    },
    onSuccess: (_d, { kind }) => {
      toast.success(`${ACTIONS[kind].title}: signed and recorded`);
      invalidate();
    },
  });

  if (batch.isError) return <ErrorState error={batch.error} onRetry={() => void batch.refetch()} />;
  const b = batch.data;
  const g = genealogy.data;
  const days = b ? daysUntil(b.expiry_date) : 0;
  const q = b?.quality_status;
  // Fetched newest-first (so the chart always covers the latest 100), drawn oldest-to-newest.
  const readings = [...(temperature.data?.items ?? [])].reverse().map((r) => ({
    t: dateTime(r.recorded_at),
    temp: Number(r.temperature),
  }));
  const cfg = action ? ACTIONS[action] : null;

  return (
    <>
      <Link href="/batches" className="mb-3 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="size-4" /> Batches
      </Link>
      <PageHeader
        title={b ? `Batch ${b.batch_number}` : "Batch"}
        description={b ? `${productLabel(b.product_id)} · Lot number ${b.lot_number}` : undefined}
        actions={
          b && (
            <>
              {canRelease && q === "PENDING" && b.release_status !== "RELEASED" && (
                <Button onClick={() => setAction("release")}>
                  <BadgeCheck /> Release
                </Button>
              )}
              {canQuarantine && (q === "APPROVED" || q === "PENDING") && (
                <Button variant="outline" onClick={() => setAction("quarantine")}>
                  <Lock /> Quarantine
                </Button>
              )}
              {canQuarantine && q === "QUARANTINED" && (
                <Button variant="outline" onClick={() => setAction("lift")}>
                  <LockOpen /> Lift hold
                </Button>
              )}
              {canRecall && (q === "APPROVED" || q === "QUARANTINED") && (
                <Button variant="destructive" onClick={() => setAction("recall")}>
                  <Undo2 /> Recall
                </Button>
              )}
              {canQuarantine && (q === "PENDING" || q === "QUARANTINED") && (
                <Button variant="ghost" onClick={() => setAction("reject")}>
                  <Ban /> Reject
                </Button>
              )}
            </>
          )
        }
      />

      {!b ? (
        <Skeleton className="h-40" />
      ) : (
        <div className="grid gap-4 lg:grid-cols-3">
          <Card>
            <CardHeader>
              <CardTitle>Status</CardTitle>
            </CardHeader>
            <CardContent>
              <Row label="Quality">
                <StatusBadge status={b.quality_status} />
              </Row>
              <Row label="Release">
                <StatusBadge status={b.release_status} />
              </Row>
              {b.status_reason && <Row label="Latest note">{b.status_reason}</Row>}
              <Row label="Manufactured">{date(b.manufacturing_date)}</Row>
              <Row label="Expires">
                {date(b.expiry_date)}{" "}
                <span className={days <= 30 ? "text-destructive" : "text-muted-foreground"}>
                  ({days < 0 ? "expired" : days === 0 ? "today" : `in ${days} ${days === 1 ? "day" : "days"}`})
                </span>
              </Row>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Quantities</CardTitle>
            </CardHeader>
            <CardContent>
              <Row label="Received">
                <span className="tabular">{qty(b.quantity_received)}</span>
              </Row>
              <Row label="Available">
                <span className="tabular">{qty(b.quantity_available)}</span>
              </Row>
              <Row label="Held in quarantine">
                <span className="tabular">{qty(b.quantity_quarantined)}</span>
              </Row>
              {g && Object.keys(g.movement_summary).length > 0 && (
                <>
                  <p className="mt-3 border-t pt-3 text-xs font-medium text-muted-foreground">Stock movements to date</p>
                  {Object.entries(g.movement_summary).map(([k, v]) => (
                    <Row key={k} label={MOVEMENT_LABELS[k] ?? humanize(k)}>
                      <span className="tabular">{qty(v)}</span>
                    </Row>
                  ))}
                </>
              )}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Certificate of Analysis</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-3 text-sm">
              {certificate.data?.available ? (
                <>
                  <Row label="Stored">
                    {certificate.data.issued ? <Badge tone="success">Issued</Badge> : <Badge tone="warning">Being generated…</Badge>}
                  </Row>
                  <Row label="Locked against changes">
                    {certificate.data.worm_protected ? `Until ${date(certificate.data.retain_until)}` : "No"}
                  </Row>
                  {certificate.data.file_sha256 && (
                    <p className="break-all font-mono text-[11px] text-muted-foreground">
                      <span className="font-sans">File fingerprint (SHA-256): </span>
                      {certificate.data.file_sha256}
                    </p>
                  )}
                  <Button variant="outline" onClick={() => openPdf(`/api/v1/certificates/${id}/download`).catch(toastError)}>
                    <FileDown /> Open certificate (PDF)
                  </Button>
                </>
              ) : (
                <p className="text-muted-foreground">Available once the batch is released with an electronic signature.</p>
              )}
            </CardContent>
          </Card>
        </div>
      )}

      <Tabs defaultValue="trace" className="mt-6">
        <TabsList>
          <TabsTrigger value="trace">Traceability</TabsTrigger>
          <TabsTrigger value="signatures">Signatures</TabsTrigger>
          <TabsTrigger value="temperature">Temperature</TabsTrigger>
        </TabsList>

        <TabsContent value="trace" className="grid gap-4 lg:grid-cols-2">
          <Card>
            <CardHeader>
              <CardTitle>Origin</CardTitle>
            </CardHeader>
            <CardContent className="text-sm">
              <Row label="Supplier">{g?.supplier ? String(g.supplier.name) : "-"}</Row>
              {(g?.receipts ?? []).map((r) => (
                <Row key={String(r.receipt_id)} label="Delivery">
                  <span className="block font-mono text-xs">
                    {String(r.receipt_number)} · {String(r.purchase_order)}
                  </span>
                  <span className="block text-xs text-muted-foreground">
                    {qty(r.quantity_accepted as string)} accepted · {dateTime(r.received_at as string)}
                  </span>
                </Row>
              ))}
              {(g?.inspections ?? []).map((i) => (
                <Row key={String(i.id)} label="QA inspection">
                  <StatusBadge status={String(i.result)} /> {dateTime(i.inspected_at as string | null)}
                </Row>
              ))}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Where it is now</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {g?.current_locations.length ? (
                <Table>
                  <THead>
                    <TR>
                      <TH>Warehouse / location</TH>
                      <TH className="text-right">On hand</TH>
                      <TH className="text-right">Held</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {g.current_locations.map((l, i) => (
                      <TR key={i}>
                        <TD className="font-mono text-xs">
                          {String(l.warehouse)} / {String(l.location)}
                        </TD>
                        <TD className="text-right tabular">{qty(l.quantity_on_hand as string)}</TD>
                        <TD className="text-right tabular">{qty(l.quantity_quarantined as string)}</TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              ) : (
                <EmptyState title="No stock on hand" />
              )}
            </CardContent>
          </Card>
          <Card className="lg:col-span-2">
            <CardHeader>
              <CardTitle>Cold-chain events affecting this batch</CardTitle>
            </CardHeader>
            <CardContent className="p-0">
              {g?.excursions.length ? (
                <Table>
                  <TBody>
                    {g.excursions.map((e) => (
                      <TR key={String(e.id)}>
                        <TD>{dateTime(e.started_at as string)}</TD>
                        <TD className="tabular">{qty(e.observed_temperature as string)} °C</TD>
                        <TD>
                          <StatusBadge status={String(e.severity)} />
                        </TD>
                        <TD>
                          <StatusBadge status={String(e.status)} />
                        </TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              ) : (
                <EmptyState
                  title="No excursions"
                  description="This batch has never been exposed to an out-of-range temperature."
                  icon={ShieldOff}
                />
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="signatures">
          <Card>
            <CardContent className="p-0">
              {g?.signatures.length ? (
                <Table>
                  <THead>
                    <TR>
                      <TH>Signed</TH>
                      <TH>Meaning</TH>
                      <TH>Signer</TH>
                      <TH>Reason</TH>
                      <TH>Record hash</TH>
                    </TR>
                  </THead>
                  <TBody>
                    {g.signatures.map((s) => (
                      <TR key={String(s.id)}>
                        <TD className="whitespace-nowrap">{dateTime(s.signed_at as string)}</TD>
                        <TD>
                          <Badge tone="brand">{humanize(String(s.meaning))}</Badge>
                        </TD>
                        <TD className="whitespace-nowrap text-sm">{s.signer_name ? String(s.signer_name) : shortId(String(s.user_id))}</TD>
                        <TD className="min-w-48 text-sm">
                          {s.reason ? String(s.reason) : <span className="text-muted-foreground">Not recorded</span>}
                        </TD>
                        <TD className="max-w-40 truncate font-mono text-xs" title={String(s.hash)}>
                          {String(s.hash)}
                        </TD>
                      </TR>
                    ))}
                  </TBody>
                </Table>
              ) : (
                <EmptyState title="No electronic signatures yet" />
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="temperature">
          <Card>
            <CardHeader>
              <CardTitle>Readings at every location that held this batch</CardTitle>
            </CardHeader>
            <CardContent className="h-72">
              {readings.length === 0 ? (
                <EmptyState title="No readings recorded" />
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={readings} margin={{ left: -10, right: 10 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                    <ReferenceArea y1={2} y2={8} fill="var(--success)" fillOpacity={0.08} />
                    <XAxis dataKey="t" tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} minTickGap={40} />
                    <YAxis unit="°" tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} />
                    <Tooltip contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", borderRadius: 8 }} />
                    <Line type="monotone" dataKey="temp" name="°C" stroke="var(--primary)" dot={false} strokeWidth={2} />
                  </LineChart>
                </ResponsiveContainer>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      {cfg && (
        <SignatureDialog
          open={!!action}
          onOpenChange={(o) => !o && setAction(null)}
          title={cfg.title}
          description={cfg.description}
          meanings={cfg.meanings}
          reasonLabel={action === "release" ? "Release notes" : "Reason"}
          confirmLabel={cfg.confirm}
          destructive={cfg.destructive}
          onSign={(p) => sign.mutateAsync({ kind: action!, p })}
        />
      )}
    </>
  );
}
