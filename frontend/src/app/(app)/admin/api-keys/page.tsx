"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, KeyRound, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/app/shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/form-controls";
import { EmptyState, ErrorState, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { useMe } from "@/lib/auth";
import { ago, cn, date, PUBLIC_API_URL } from "@/lib/utils";

type ApiKey = Schemas["ApiKeyRead"];

function CreateKey({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onCreated: (k: Schemas["ApiKeyCreated"]) => void;
}) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  // A key can only be granted permissions its creator holds.
  const grantable = useMemo(() => [...(me?.permissions ?? [])].sort(), [me]);
  const [name, setName] = useState("");
  const [expires, setExpires] = useState("90");
  const [perms, setPerms] = useState<Set<string>>(new Set(["inventory.read"]));

  const create = useMutation({
    mutationFn: () =>
      unwrap(api.POST("/api/v1/api-keys", { body: { name, permissions: [...perms], expires_in_days: expires ? Number(expires) : null } })),
    onSuccess: (k) => {
      void qc.invalidateQueries({ queryKey: ["api-keys"] });
      onOpenChange(false);
      setName("");
      onCreated(k);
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
            <DialogTitle>New integration key</DialogTitle>
            <DialogDescription>
              For ERP, LIMS or WMS integrations. Send it as the X-API-Key header. Scope it to the least privilege needed.
            </DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-[1fr_12rem] gap-3">
            <Field label="Name" htmlFor="k-name">
              <Input id="k-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="SAP S/4 inventory sync" required />
            </Field>
            <Field required label="Expires" htmlFor="k-exp">
              <Select id="k-exp" value={expires} onChange={(e) => setExpires(e.target.value)}>
                <option value="30">In 30 days</option>
                <option value="90">In 90 days</option>
                <option value="365">In 1 year</option>
                <option value="">Never</option>
              </Select>
            </Field>
          </div>
          <fieldset className="grid max-h-72 gap-1 overflow-y-auto rounded-md border p-3 sm:grid-cols-2">
            <legend className="px-1 text-xs font-semibold text-muted-foreground">Permissions ({perms.size})</legend>
            {grantable.map((p) => (
              <label key={p} className="flex items-center gap-2 font-mono text-xs">
                <input
                  type="checkbox"
                  className="size-4 accent-[var(--primary)]"
                  checked={perms.has(p)}
                  onChange={(e) => {
                    const next = new Set(perms);
                    if (e.target.checked) next.add(p);
                    else next.delete(p);
                    setPerms(next);
                  }}
                />
                {p}
              </label>
            ))}
          </fieldset>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" disabled={!perms.size} loading={create.isPending}>
              Create key
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export default function ApiKeysPage() {
  const qc = useQueryClient();
  const [creating, setCreating] = useState(false);
  const [created, setCreated] = useState<Schemas["ApiKeyCreated"] | null>(null);
  const [showRevoked, setShowRevoked] = useState(false);
  const keys = useQuery({
    queryKey: ["api-keys", showRevoked],
    queryFn: () => unwrap(api.GET("/api/v1/api-keys", { params: { query: { include_revoked: showRevoked } } })),
  });
  const revoke = useMutation({
    mutationFn: (k: ApiKey) => unwrap(api.DELETE("/api/v1/api-keys/{key_id}", { params: { path: { key_id: k.id } } })),
    onSuccess: (k) => {
      toast.success(`${k.name} revoked`);
      void qc.invalidateQueries({ queryKey: ["api-keys"] });
    },
  });

  return (
    <>
      <PageHeader
        title="API keys"
        description="Keys that let other systems connect to PharmaTrace. Each key is shown once when created and never stored in readable form."
        actions={
          <>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="size-4 accent-[var(--primary)]"
                checked={showRevoked}
                onChange={(e) => setShowRevoked(e.target.checked)}
              />
              Show revoked
            </label>
            <Button onClick={() => setCreating(true)}>
              <Plus /> New key
            </Button>
          </>
        }
      />
      <Card>
        <CardContent className="p-0">
          {keys.isLoading ? (
            <TableSkeleton />
          ) : keys.isError ? (
            <ErrorState error={keys.error} onRetry={() => void keys.refetch()} />
          ) : !keys.data?.length ? (
            <EmptyState title="No API keys" icon={KeyRound} />
          ) : (
            <Table>
              <THead>
                <TR>
                  <TH>Name</TH>
                  <TH>Prefix</TH>
                  <TH>Scopes</TH>
                  <TH>Last used</TH>
                  <TH>Expires</TH>
                  <TH />
                </TR>
              </THead>
              <TBody>
                {keys.data.map((k) => {
                  const expired = k.expires_at && new Date(k.expires_at) < new Date();
                  return (
                    <TR key={k.id} className={cn((k.revoked_at || expired) && "opacity-60")}>
                      <TD className="font-medium">{k.name}</TD>
                      <TD className="font-mono text-xs">{k.prefix}…</TD>
                      <TD className="max-w-80">
                        <div className="flex flex-wrap gap-1">
                          {k.permissions.slice(0, 4).map((p) => (
                            <Badge key={p} className="font-mono">
                              {p}
                            </Badge>
                          ))}
                          {k.permissions.length > 4 && <Badge title={k.permissions.join(", ")}>+{k.permissions.length - 4}</Badge>}
                        </div>
                      </TD>
                      <TD className="text-sm">{k.last_used_at ? ago(k.last_used_at) : "Never"}</TD>
                      <TD className="text-sm">{k.expires_at ? date(k.expires_at) : "Never"}</TD>
                      <TD className="text-right">
                        {k.revoked_at ? (
                          <Badge tone="danger">revoked</Badge>
                        ) : expired ? (
                          <Badge tone="warning">expired</Badge>
                        ) : (
                          <Button size="sm" variant="ghost" className="text-destructive" onClick={() => revoke.mutate(k)}>
                            Revoke
                          </Button>
                        )}
                      </TD>
                    </TR>
                  );
                })}
              </TBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <CreateKey open={creating} onOpenChange={setCreating} onCreated={setCreated} />
      <Dialog open={!!created} onOpenChange={(o) => !o && setCreated(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Copy your new key</DialogTitle>
            <DialogDescription>
              This is the only time the full key is shown. Store it in your integration&apos;s secret store.
            </DialogDescription>
          </DialogHeader>
          <div className="flex items-center gap-2">
            <code className="flex-1 break-all rounded-md bg-muted p-3 font-mono text-sm">{created?.api_key}</code>
            <Button
              variant="outline"
              size="icon"
              aria-label="Copy key"
              onClick={() => void navigator.clipboard.writeText(created?.api_key ?? "").then(() => toast.success("Copied"))}
            >
              <Copy />
            </Button>
          </div>
          <p className="text-sm text-muted-foreground">
            Try it: lists products if the key has the <i>product.read</i> permission.
          </p>
          <pre className="overflow-x-auto rounded-md bg-muted p-3 font-mono text-xs">
            {`curl -H "X-API-Key: ${created?.api_key ?? ""}" \\\n  ${PUBLIC_API_URL}/api/v1/products`}
          </pre>
          <DialogFooter>
            <Button onClick={() => setCreated(null)}>Done</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
