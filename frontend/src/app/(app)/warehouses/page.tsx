"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MapPin, MoreHorizontal, Plus, Snowflake, Trash2, Warehouse as WarehouseIcon } from "lucide-react";
import { Suspense, useEffect, useState } from "react";
import { toast } from "sonner";

import { DeleteDialog, type DeleteTarget, SelectCheckbox, SelectionBar, useSelection } from "@/components/app/bulk-delete";
import { PageHeader } from "@/components/app/shell";
import { Badge, StatusBadge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea, CountrySelect } from "@/components/ui/form-controls";
import { FilterSelect } from "@/components/ui/filter-bar";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/menus";
import { EmptyState, ErrorState, Skeleton, TBody, TD, TH, THead, TR, Table } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { useCan } from "@/lib/auth";
import { useUrlState, useUsers } from "@/lib/hooks";
import { cn, humanize, qty } from "@/lib/utils";
import { countryName } from "@/lib/countries";

type Warehouse = Schemas["WarehouseRead"];
type Location = Schemas["StorageLocationRead"];
type Zone = Schemas["TemperatureZoneEnum"];
const ZONES: Zone[] = ["AMBIENT_15_25C", "REFRIGERATED_2_8C", "FROZEN_MINUS_20C", "ULTRA_LOW_MINUS_80C", "CRYO_LN2"];
const DEFAULTS = { selected: "", status: "ACTIVE" };

function WarehouseForm({
  warehouse,
  open,
  onOpenChange,
}: {
  warehouse: Warehouse | null;
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const qc = useQueryClient();
  const users = useUsers();
  const blank = {
    code: "",
    name: "",
    temperature_controlled: true,
    address: "",
    city: "",
    country: "",
    manager_id: "",
  };
  const [form, setForm] = useState(blank);
  useEffect(() => {
    if (!open) return;
    setForm(
      warehouse
        ? {
            code: warehouse.code,
            name: warehouse.name,
            temperature_controlled: warehouse.temperature_controlled,
            address: warehouse.address ?? "",
            city: warehouse.city ?? "",
            country: warehouse.country ?? "",
            manager_id: warehouse.manager_id ?? "",
          }
        : blank,
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, warehouse]);

  const save = useMutation({
    mutationFn: () => {
      const { code, ...rest } = form;
      const body = {
        ...rest,
        address: rest.address || null,
        city: rest.city || null,
        country: rest.country || null,
        manager_id: rest.manager_id || null,
      };
      return warehouse
        ? unwrap(
            api.PATCH("/api/v1/warehouses/{warehouse_id}", {
              params: { path: { warehouse_id: warehouse.id } },
              body,
            }),
          )
        : unwrap(api.POST("/api/v1/warehouses", { body: { ...body, code } }));
    },
    onSuccess: () => {
      toast.success(warehouse ? "Warehouse updated" : "Warehouse created");
      void qc.invalidateQueries({ queryKey: ["warehouses"] });
      void qc.invalidateQueries({ queryKey: ["lookup", "warehouses"] });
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
            save.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>{warehouse ? `Edit ${warehouse.code}` : "New warehouse"}</DialogTitle>
          </DialogHeader>
          <div className="grid grid-cols-[8rem_1fr] gap-3">
            <Field label="Code" htmlFor="w-code">
              <Input
                id="w-code"
                value={form.code}
                disabled={!!warehouse}
                onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase() })}
                required
              />
            </Field>
            <Field label="Name" htmlFor="w-name">
              <Input id="w-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} required />
            </Field>
          </div>
          <Field label="Address" htmlFor="w-addr">
            <Textarea id="w-addr" rows={2} value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="City" htmlFor="w-city">
              <Input id="w-city" value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })} />
            </Field>
            <Field label="Country" htmlFor="w-country">
              <CountrySelect id="w-country" value={form.country} onChange={(e) => setForm({ ...form, country: e.target.value })} />
            </Field>
          </div>
          <Field label="Site manager" htmlFor="w-mgr">
            <Select id="w-mgr" value={form.manager_id} onChange={(e) => setForm({ ...form, manager_id: e.target.value })}>
              <option value="">None</option>
              {users.data?.items.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.first_name} {u.last_name}
                </option>
              ))}
            </Select>
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-[var(--primary)]"
              checked={form.temperature_controlled}
              onChange={(e) => setForm({ ...form, temperature_controlled: e.target.checked })}
            />
            Temperature-controlled facility
          </label>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending}>
              Save
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function LocationForm({
  warehouseId,
  location,
  open,
  onOpenChange,
}: {
  warehouseId: string;
  location: Location | null;
  open: boolean;
  onOpenChange: (o: boolean) => void;
}) {
  const qc = useQueryClient();
  const blank = {
    code: "",
    name: "",
    zone: "A",
    shelf: "01",
    bin: "01",
    temperature_zone: "REFRIGERATED_2_8C" as Zone,
    capacity: "1000",
  };
  const [form, setForm] = useState(blank);
  useEffect(() => {
    if (!open) return;
    setForm(
      location
        ? {
            code: location.code,
            name: location.name ?? "",
            zone: location.zone,
            shelf: location.shelf,
            bin: location.bin,
            temperature_zone: location.temperature_zone,
            capacity: String(Number(location.capacity)),
          }
        : blank,
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, location]);

  const save = useMutation({
    mutationFn: () => {
      const { code, ...rest } = form;
      const body = { ...rest, name: rest.name || null };
      return location
        ? unwrap(
            api.PATCH("/api/v1/locations/{location_id}", {
              params: { path: { location_id: location.id } },
              body,
            }),
          )
        : unwrap(
            api.POST("/api/v1/warehouses/{warehouse_id}/locations", {
              params: { path: { warehouse_id: warehouseId } },
              body: { ...body, code },
            }),
          );
    },
    onSuccess: () => {
      toast.success("Location saved");
      for (const k of ["warehouses", "locations"]) void qc.invalidateQueries({ queryKey: [k] });
      void qc.invalidateQueries({ queryKey: ["lookup", "warehouses"] });
      onOpenChange(false);
    },
  });

  const bind = (k: keyof typeof blank) => ({
    id: `l-${k}`,
    value: form[k],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setForm({ ...form, [k]: e.target.value }),
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form
          className="grid gap-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>{location ? `Edit ${location.code}` : "New storage location"}</DialogTitle>
            <DialogDescription>
              Put-away and transfers are blocked when a product&apos;s storage condition does not match the zone.
            </DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Code" htmlFor="l-code">
              <Input {...bind("code")} disabled={!!location} required placeholder="COLD-A-01" />
            </Field>
            <Field label="Name" htmlFor="l-name">
              <Input {...bind("name")} />
            </Field>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <Field label="Zone" htmlFor="l-zone">
              <Input {...bind("zone")} required />
            </Field>
            <Field label="Shelf" htmlFor="l-shelf">
              <Input {...bind("shelf")} required />
            </Field>
            <Field label="Bin" htmlFor="l-bin">
              <Input {...bind("bin")} required />
            </Field>
          </div>
          <div className="grid grid-cols-[1fr_8rem] gap-3">
            <Field required label="Temperature zone" htmlFor="l-temperature_zone">
              <Select {...bind("temperature_zone")}>
                {ZONES.map((z) => (
                  <option key={z} value={z}>
                    {humanize(z)}
                  </option>
                ))}
              </Select>
            </Field>
            <Field label="Capacity" htmlFor="l-capacity">
              <Input type="number" min="0" step="any" {...bind("capacity")} required />
            </Field>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending}>
              Save
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function LocationsPanel({ warehouse }: { warehouse: Warehouse }) {
  const qc = useQueryClient();
  const canManage = useCan("warehouse.manage");
  const [form, setForm] = useState<{
    open: boolean;
    location: Location | null;
  }>({ open: false, location: null });
  const [deleting, setDeleting] = useState<DeleteTarget[] | null>(null);
  const locations = useQuery({
    queryKey: ["locations", warehouse.id],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/warehouses/{warehouse_id}/locations", {
          params: {
            path: { warehouse_id: warehouse.id },
            query: { include_inactive: true },
          },
        }),
      ),
  });
  const retire = useMutation({
    mutationFn: (l: Location) =>
      unwrap(
        api.DELETE("/api/v1/locations/{location_id}", {
          params: { path: { location_id: l.id } },
        }),
      ),
    onSuccess: () => {
      toast.success("Location deactivated");
      void qc.invalidateQueries({ queryKey: ["locations"] });
      void qc.invalidateQueries({ queryKey: ["lookup", "warehouses"] });
    },
  });
  const sel = useSelection(locations.data?.map((l) => l.id) ?? []);
  const restore = useMutation({
    mutationFn: (l: Location) =>
      unwrap(
        api.POST("/api/v1/locations/{location_id}/reactivate", {
          params: { path: { location_id: l.id } },
        }),
      ),
    onSuccess: (l) => {
      toast.success(`Location ${l.code} is active again`);
      void qc.invalidateQueries({ queryKey: ["locations"] });
      void qc.invalidateQueries({ queryKey: ["lookup", "warehouses"] });
    },
  });

  return (
    <Card>
      <CardHeader className="flex-row items-start justify-between">
        <div>
          <CardTitle>
            {warehouse.code} · {warehouse.name}
          </CardTitle>
          <CardDescription>
            {[warehouse.address, warehouse.city, countryName(warehouse.country)].filter(Boolean).join(", ") || "No address on file"}
          </CardDescription>
        </div>
        {canManage && (
          <Button size="sm" onClick={() => setForm({ open: true, location: null })}>
            <Plus /> Location
          </Button>
        )}
      </CardHeader>
      <CardContent className="p-0">
        {locations.isLoading ? (
          <Skeleton className="m-5 h-32" />
        ) : !locations.data?.length ? (
          <EmptyState title="No storage locations" icon={MapPin} />
        ) : (
          <>
            {canManage && (
              <div className="pt-3">
                <SelectionBar
                  count={sel.selected.length}
                  noun={sel.selected.length === 1 ? "location" : "locations"}
                  onClear={sel.clear}
                  onDelete={() => setDeleting(locations.data!.filter((l) => sel.has(l.id)).map((l) => ({ id: l.id, label: l.code })))}
                />
              </div>
            )}
            <Table>
              <THead>
                <TR>
                  {canManage && (
                    <TH className="w-10">
                      <SelectCheckbox checked={sel.all} indeterminate={sel.some} onChange={sel.toggleAll} label="Select all locations" />
                    </TH>
                  )}
                  <TH>Code</TH>
                  <TH>Zone / shelf / bin</TH>
                  <TH>Temperature zone</TH>
                  <TH className="text-right">Capacity</TH>
                  <TH>Status</TH>
                  <TH />
                </TR>
              </THead>
              <TBody>
                {locations.data.map((l) => (
                  <TR key={l.id} className={cn(l.status !== "ACTIVE" && "opacity-60", sel.has(l.id) && "bg-primary/5")}>
                    {canManage && (
                      <TD>
                        <SelectCheckbox checked={sel.has(l.id)} onChange={() => sel.toggle(l.id)} label={`Select ${l.code}`} />
                      </TD>
                    )}
                    <TD>
                      <span className="font-mono text-sm">{l.code}</span>
                      {l.name && <span className="block text-xs text-muted-foreground">{l.name}</span>}
                    </TD>
                    <TD className="font-mono text-xs">
                      {l.zone} / {l.shelf} / {l.bin}
                    </TD>
                    <TD>
                      <Badge tone={l.temperature_zone === "AMBIENT_15_25C" ? "neutral" : "info"}>{humanize(l.temperature_zone)}</Badge>
                    </TD>
                    <TD className="text-right tabular">{qty(l.capacity, 0)}</TD>
                    <TD>
                      <StatusBadge status={l.status} />
                    </TD>
                    <TD className="whitespace-nowrap text-right">
                      {canManage && (
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="icon" aria-label={`Actions for ${l.code}`}>
                              <MoreHorizontal />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            {l.status === "ACTIVE" && (
                              <>
                                <DropdownMenuItem onSelect={() => setForm({ open: true, location: l })}>Edit</DropdownMenuItem>
                                <DropdownMenuItem onSelect={() => retire.mutate(l)}>Deactivate</DropdownMenuItem>
                              </>
                            )}
                            {l.status !== "ACTIVE" && warehouse.status === "ACTIVE" && (
                              <DropdownMenuItem disabled={restore.isPending} onSelect={() => restore.mutate(l)}>
                                Reactivate
                              </DropdownMenuItem>
                            )}
                            <DropdownMenuSeparator />
                            <DropdownMenuItem className="text-destructive" onSelect={() => setDeleting([{ id: l.id, label: l.code }])}>
                              Delete…
                            </DropdownMenuItem>
                          </DropdownMenuContent>
                        </DropdownMenu>
                      )}
                    </TD>
                  </TR>
                ))}
              </TBody>
            </Table>
          </>
        )}
      </CardContent>
      <DeleteDialog
        targets={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        path="/api/v1/warehouses/locations/delete"
        noun={{ one: "location", many: "locations" }}
        invalidate={[["locations"], ["warehouses"], ["lookup", "warehouses"]]}
        onDeleted={sel.clear}
      />
      <LocationForm
        warehouseId={warehouse.id}
        location={form.location}
        open={form.open}
        onOpenChange={(o) => setForm((s) => ({ ...s, open: o }))}
      />
    </Card>
  );
}

function WarehousesView() {
  const qc = useQueryClient();
  const [f, set] = useUrlState(DEFAULTS);
  const canManage = useCan("warehouse.manage");
  const [form, setForm] = useState<{
    open: boolean;
    warehouse: Warehouse | null;
  }>({ open: false, warehouse: null });
  const [deleting, setDeleting] = useState<DeleteTarget[] | null>(null);
  const list = useQuery({
    queryKey: ["warehouses", f.status],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/warehouses", {
          params: {
            query: {
              status: f.status,
              limit: 100,
              sort_by: "code",
              sort_order: "asc",
            },
          },
        }),
      ),
  });
  const deactivate = useMutation({
    mutationFn: (w: Warehouse) =>
      unwrap(
        api.DELETE("/api/v1/warehouses/{warehouse_id}", {
          params: { path: { warehouse_id: w.id } },
        }),
      ),
    onSuccess: () => {
      toast.success("Warehouse deactivated");
      void qc.invalidateQueries({ queryKey: ["warehouses"] });
    },
  });
  const reactivate = useMutation({
    mutationFn: (w: Warehouse) =>
      unwrap(
        api.POST("/api/v1/warehouses/{warehouse_id}/reactivate", {
          params: { path: { warehouse_id: w.id } },
        }),
      ),
    onSuccess: (w) => {
      toast.success(`${w.name} is active again`);
      void qc.invalidateQueries({ queryKey: ["warehouses"] });
    },
  });

  const items = list.data?.items ?? [];
  const selected = items.find((w) => w.id === f.selected) ?? items[0];

  return (
    <>
      <PageHeader
        title="Warehouses"
        description="Your sites and the storage locations inside them, each with its temperature zone."
        actions={
          <>
            <FilterSelect aria-label="Status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
              <option value="ACTIVE">Active</option>
              <option value="INACTIVE">Inactive</option>
              <option value="ALL">All</option>
            </FilterSelect>
            {canManage && (
              <Button onClick={() => setForm({ open: true, warehouse: null })}>
                <Plus /> New warehouse
              </Button>
            )}
          </>
        }
      />
      {list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : list.isLoading ? (
        <Skeleton className="h-64" />
      ) : !items.length ? (
        <EmptyState title="No warehouses" icon={WarehouseIcon} />
      ) : (
        <div className="grid gap-4 lg:grid-cols-[20rem_1fr]">
          <div className="grid content-start gap-2">
            {items.map((w) => {
              const active = w.storage_locations.filter((l) => l.status === "ACTIVE").length;
              return (
                <div
                  key={w.id}
                  className={cn(
                    "relative rounded-lg border bg-card p-4 text-left transition-colors focus-within:ring-2 focus-within:ring-ring hover:bg-accent",
                    selected?.id === w.id && "border-primary ring-1 ring-primary",
                  )}
                >
                  <div className="flex items-center justify-between">
                    <button
                      type="button"
                      onClick={() => set({ selected: w.id })}
                      aria-pressed={selected?.id === w.id}
                      className="font-mono text-sm font-semibold outline-none after:absolute after:inset-0 after:rounded-lg"
                    >
                      {w.code}
                    </button>
                    <StatusBadge status={w.status} />
                  </div>
                  <p className="mt-1 text-sm">{w.name}</p>
                  <p className="mt-1 text-xs text-muted-foreground">Site manager: {w.manager_name ?? "Not assigned"}</p>
                  <p className="mt-2 flex items-center gap-3 text-xs text-muted-foreground">
                    <span>{active} locations</span>
                    {w.temperature_controlled && (
                      <span className="inline-flex items-center gap-1">
                        <Snowflake className="size-3" /> Temperature-controlled
                      </span>
                    )}
                  </p>
                  {canManage && selected?.id === w.id && w.status !== "ACTIVE" && (
                    <div className="relative z-10 mt-3 flex gap-1">
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={reactivate.isPending}
                        onClick={(e) => {
                          e.stopPropagation();
                          reactivate.mutate(w);
                        }}
                      >
                        Reactivate
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-destructive"
                        onClick={(e) => {
                          e.stopPropagation();
                          setDeleting([{ id: w.id, label: `${w.name} (${w.code})` }]);
                        }}
                      >
                        <Trash2 /> Delete
                      </Button>
                    </div>
                  )}
                  {canManage && selected?.id === w.id && w.status === "ACTIVE" && (
                    <div className="relative z-10 mt-3 flex gap-1">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={(e) => {
                          e.stopPropagation();
                          setForm({ open: true, warehouse: w });
                        }}
                      >
                        Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-destructive"
                        onClick={(e) => {
                          e.stopPropagation();
                          deactivate.mutate(w);
                        }}
                      >
                        Deactivate
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-destructive"
                        aria-label={`Delete ${w.code}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setDeleting([{ id: w.id, label: `${w.name} (${w.code})` }]);
                        }}
                      >
                        <Trash2 />
                      </Button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
          {selected && <LocationsPanel warehouse={selected} />}
        </div>
      )}
      <DeleteDialog
        targets={deleting}
        onOpenChange={(o) => !o && setDeleting(null)}
        path="/api/v1/warehouses/delete"
        noun={{ one: "warehouse", many: "warehouses" }}
        invalidate={[["warehouses"], ["locations"], ["lookup", "warehouses"]]}
        onDeleted={() => set({ selected: "" })}
      />
      <WarehouseForm warehouse={form.warehouse} open={form.open} onOpenChange={(o) => setForm((s) => ({ ...s, open: o }))} />
    </>
  );
}

export default function WarehousesPage() {
  return (
    <Suspense>
      <WarehousesView />
    </Suspense>
  );
}
