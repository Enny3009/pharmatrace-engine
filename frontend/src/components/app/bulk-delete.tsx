"use client";

import { useMutation, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { Trash2, X } from "lucide-react";
import * as React from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { errorText } from "@/lib/errors";
import { cn } from "@/lib/utils";

type Result = Schemas["BulkDeleteResult"];

export type DeletePath =
  | "/api/v1/products/delete"
  | "/api/v1/product-categories/delete"
  | "/api/v1/suppliers/delete"
  | "/api/v1/warehouses/delete"
  | "/api/v1/warehouses/locations/delete";

export type DeleteTarget = { id: string; label: string };

/**
 * Row selection for a table page. Selection only ever holds rows that are on screen, so changing
 * page or filters never deletes something the user can no longer see.
 */
export function useSelection(visibleIds: string[]) {
  const [picked, setPicked] = React.useState<Set<string>>(new Set());
  const key = visibleIds.join(",");
  const visible = React.useMemo(() => new Set(visibleIds), [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const selected = React.useMemo(() => [...picked].filter((id) => visible.has(id)), [picked, visible]);
  const all = visibleIds.length > 0 && selected.length === visibleIds.length;
  return {
    selected,
    has: (id: string) => picked.has(id) && visible.has(id),
    toggle: (id: string) =>
      setPicked((s) => {
        const next = new Set(s);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        return next;
      }),
    toggleAll: () => setPicked(all ? new Set() : new Set(visibleIds)),
    clear: () => setPicked(new Set()),
    all,
    some: selected.length > 0 && !all,
  };
}

export function SelectCheckbox({
  checked,
  indeterminate,
  onChange,
  label,
  className,
}: {
  checked: boolean;
  indeterminate?: boolean;
  onChange: () => void;
  label: string;
  className?: string;
}) {
  const ref = React.useRef<HTMLInputElement>(null);
  React.useEffect(() => {
    if (ref.current) ref.current.indeterminate = !!indeterminate;
  }, [indeterminate]);
  return (
    <input
      ref={ref}
      type="checkbox"
      aria-label={label}
      checked={checked}
      onChange={onChange}
      className={cn("size-4 cursor-pointer rounded border-input align-middle accent-[var(--primary)]", className)}
    />
  );
}

/** Shown above a table while rows are selected. */
export function SelectionBar({
  count,
  noun,
  onDelete,
  onClear,
}: {
  count: number;
  noun: string;
  onDelete: () => void;
  onClear: () => void;
}) {
  if (!count) return null;
  return (
    <div
      role="region"
      aria-label="Selected rows"
      className="mx-5 mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-primary/25 bg-primary/5 px-4 py-2"
    >
      <p className="text-sm font-medium">
        {count} {noun} selected
      </p>
      <div className="flex gap-2">
        <Button size="sm" variant="ghost" onClick={onClear}>
          <X /> Clear selection
        </Button>
        <Button size="sm" variant="destructive" onClick={onDelete}>
          <Trash2 /> Delete
        </Button>
      </div>
    </div>
  );
}

/**
 * Confirms a permanent delete, then reports the outcome. Records with history are never removed
 * by the server: they come back as "kept" with the reason, and the dialog lists them.
 */
export function DeleteDialog({
  targets,
  onOpenChange,
  path,
  noun,
  invalidate,
  onDeleted,
}: {
  targets: DeleteTarget[] | null;
  onOpenChange: (open: boolean) => void;
  path: DeletePath;
  noun: { one: string; many: string };
  invalidate: QueryKey[];
  onDeleted?: (ids: string[]) => void;
}) {
  const qc = useQueryClient();
  const [result, setResult] = React.useState<Result | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const open = !!targets?.length;
  React.useEffect(() => {
    if (open) {
      setResult(null);
      setError(null);
    }
  }, [open]);

  const run = useMutation({
    meta: { silent: true },
    mutationFn: (ids: string[]) => unwrap(api.POST(path, { body: { ids } })) as Promise<Result>,
    onSuccess: (r) => {
      for (const key of invalidate) void qc.invalidateQueries({ queryKey: key });
      onDeleted?.(r.deleted.map((d) => d.id));
      const n = r.deleted.length;
      if (!r.skipped.length) {
        toast.success(n === 1 ? `${r.deleted[0]!.label} deleted` : `${n} ${noun.many} deleted`);
        onOpenChange(false);
      } else {
        setResult(r);
      }
    },
    onError: (e) => setError(errorText(e)),
  });

  const count = targets?.length ?? 0;
  const word = count === 1 ? noun.one : noun.many;
  const shown = (targets ?? []).slice(0, 8);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        {result ? (
          <>
            <DialogHeader>
              <DialogTitle>
                {result.deleted.length ? `${result.deleted.length} deleted, ` : "Nothing deleted, "}
                {result.skipped.length} kept
              </DialogTitle>
              <DialogDescription>These have history, so they were kept. You can deactivate them instead.</DialogDescription>
            </DialogHeader>
            <ul className="grid max-h-72 gap-2 overflow-y-auto text-sm">
              {result.skipped.map((s) => (
                <li key={s.id} className="rounded-md border px-3 py-2">
                  <span className="font-medium">{s.label ?? "Unknown record"}</span>
                  <span className="block text-muted-foreground">{s.reason}</span>
                </li>
              ))}
            </ul>
            <DialogFooter>
              <Button onClick={() => onOpenChange(false)}>Close</Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>Delete {count === 1 ? targets![0]!.label : `${count} ${word}`}?</DialogTitle>
              <DialogDescription>
                This removes the {word} permanently and cannot be undone. Only records that nothing refers to are deleted; anything with
                history (stock, orders, deliveries, readings) is kept and listed with the reason.
              </DialogDescription>
            </DialogHeader>
            {count > 1 && (
              <ul className="grid gap-1 text-sm">
                {shown.map((t) => (
                  <li key={t.id} className="truncate">
                    {t.label}
                  </li>
                ))}
                {count > shown.length && <li className="text-muted-foreground">and {count - shown.length} more</li>}
              </ul>
            )}
            {error && (
              <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
                {error}
              </p>
            )}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
                Cancel
              </Button>
              <Button variant="destructive" loading={run.isPending} onClick={() => run.mutate(targets!.map((t) => t.id))}>
                <Trash2 /> Delete
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
