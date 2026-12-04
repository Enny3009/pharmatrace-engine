"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, KeyRound, Plus, Thermometer } from "lucide-react";
import { Suspense, useEffect, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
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
import { clean, useLabels, useLocationOptions, useUrlState } from "@/lib/hooks";
import { ago, cn, dateTime, humanize, qty } from "@/lib/utils";

type Excursion = Schemas["TemperatureExcursionRead"];
type Device = Schemas["TemperatureDeviceRead"];
const DEFAULTS = {
  tab: "excursions",
  page: "1",
  status: "",
  severity: "",
  location_id: "",
};

function duration(seconds: number) {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`;
  return `${(seconds / 3600).toFixed(1)} h`;
}

/* ---------------------------------------------------------------- excursions */

function ExcursionDialog({ excursion, onClose }: { excursion: Excursion | null; onClose: () => void }) {
  const qc = useQueryClient();
  const { locationLabel } = useLabels();
  const canResolve = useCan("temperature.excursion.resolve");
  const [notes, setNotes] = useState("");
  const [resolution, setResolution] = useState("");
  const [impact, setImpact] = useState<Schemas["ExcursionResolve"]["product_impact"]>("NO_IMPACT");
  useEffect(() => {
    setNotes("");
    setResolution("");
    setImpact("NO_IMPACT");
  }, [excursion]);

  const records = useQuery({
    queryKey: ["excursions", excursion?.id, "records"],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/temperature/excursions/{excursion_id}/records", {
          params: { path: { excursion_id: excursion!.id } },
        }),
      ),
    enabled: !!excursion,
  });

  const act = useMutation({
    mutationFn: async (kind: "investigate" | "resolve" | "close") => {
      const path = { params: { path: { excursion_id: excursion!.id } } };
      if (kind === "investigate")
        return unwrap(api.POST("/api/v1/temperature/excursions/{excursion_id}/investigate", { ...path, body: { notes } }));
      if (kind === "resolve")
        return unwrap(
          api.POST("/api/v1/temperature/excursions/{excursion_id}/resolve", {
            ...path,
            body: { resolution, product_impact: impact },
          }),
        );
      return unwrap(api.POST("/api/v1/temperature/excursions/{excursion_id}/close", path));
    },
    onSuccess: (e) => {
      toast.success(`Excursion ${e.status.toLowerCase()}`);
      for (const k of ["excursions", "batches", "inventory", "reports"]) void qc.invalidateQueries({ queryKey: [k] });
      onClose();
    },
  });

  const e = excursion;
  const data = (records.data ?? []).map((r) => ({
    t: dateTime(r.recorded_at),
    temp: Number(r.temperature),
  }));

  return (
    <Dialog open={!!e} onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide>
        {e && (
          <>
            <DialogHeader>
              <DialogTitle>
                Excursion at {locationLabel(e.storage_location_id)}: {qty(e.observed_temperature, 1)} °C
              </DialogTitle>
              <DialogDescription>
                Allowed {qty(e.allowed_minimum, 1)} to {qty(e.allowed_maximum, 1)} °C · started {dateTime(e.started_at)} ·{" "}
                {e.ended_at ? `lasted ${duration(e.duration_seconds)}` : "still ongoing"}
              </DialogDescription>
            </DialogHeader>
            <div className="flex gap-2">
              <StatusBadge status={e.severity} />
              <StatusBadge status={e.status} />
            </div>
            <div className="h-56">
              {data.length ? (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={data} margin={{ left: -10, right: 10 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                    <ReferenceLine y={Number(e.allowed_maximum)} stroke="var(--destructive)" strokeDasharray="4 4" />
                    <ReferenceLine y={Number(e.allowed_minimum)} stroke="var(--info)" strokeDasharray="4 4" />
                    <XAxis dataKey="t" tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} minTickGap={40} />
                    <YAxis unit="°" tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} domain={["auto", "auto"]} />
                    <Tooltip
                      contentStyle={{
                        background: "var(--card)",
                        border: "1px solid var(--border)",
                        borderRadius: 8,
                      }}
                    />
                    <Line type="monotone" dataKey="temp" name="°C" stroke="var(--primary)" strokeWidth={2} />
                  </LineChart>
                </ResponsiveContainer>
              ) : (
                <EmptyState title="No readings linked" />
              )}
            </div>
            {e.investigation_notes && (
              <div className="rounded-md bg-muted p-3 text-sm">
                <p className="mb-1 text-xs font-medium text-muted-foreground">Investigation record</p>
                <p className="whitespace-pre-wrap">{e.investigation_notes}</p>
              </div>
            )}

            {canResolve && e.status === "OPEN" && (
              <Field
                label="Start investigation"
                htmlFor="ex-notes"
                hint="Affected stock stays on quarantine hold while the excursion is open."
              >
                <Textarea
                  id="ex-notes"
                  value={notes}
                  onChange={(ev) => setNotes(ev.target.value)}
                  placeholder="Initial assessment, door logs, HVAC status…"
                />
              </Field>
            )}
            {canResolve && (e.status === "OPEN" || e.status === "INVESTIGATING") && (
              <div className="grid gap-3 sm:grid-cols-[1fr_14rem]">
                <Field label="Resolution / root cause" htmlFor="ex-res">
                  <Textarea id="ex-res" value={resolution} onChange={(ev) => setResolution(ev.target.value)} />
                </Field>
                <Field label="Product impact" htmlFor="ex-impact" hint="NO_IMPACT lifts the automatic hold.">
                  <Select id="ex-impact" value={impact} onChange={(ev) => setImpact(ev.target.value as typeof impact)}>
                    <option value="NO_IMPACT">No impact (stability data OK)</option>
                    <option value="QUARANTINE_MAINTAINED">Keep in quarantine</option>
                    <option value="DESTROY">Destroy affected stock</option>
                  </Select>
                </Field>
              </div>
            )}
            <DialogFooter>
              {canResolve && e.status === "OPEN" && (
                <Button
                  variant="outline"
                  disabled={notes.trim().length < 5}
                  loading={act.isPending && act.variables === "investigate"}
                  onClick={() => act.mutate("investigate")}
                >
                  Start investigation
                </Button>
              )}
              {canResolve && (e.status === "OPEN" || e.status === "INVESTIGATING") && (
                <Button
                  disabled={resolution.trim().length < 5}
                  loading={act.isPending && act.variables === "resolve"}
                  onClick={() => act.mutate("resolve")}
                >
                  Resolve
                </Button>
              )}
              {canResolve && e.status === "RESOLVED" && (
                <Button loading={act.isPending} onClick={() => act.mutate("close")}>
                  Close excursion
                </Button>
              )}
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function ExcursionsTab({ f, set }: { f: typeof DEFAULTS; set: (p: Partial<typeof DEFAULTS>) => void }) {
  const { locationLabel } = useLabels();
  const [open, setOpen] = useState<Excursion | null>(null);
  const list = useQuery({
    queryKey: ["excursions", "list", f.status, f.severity, f.location_id, f.page],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/temperature/excursions", {
          params: {
            query: clean({
              page: Number(f.page),
              limit: 25,
              status: f.status,
              severity: f.severity,
              location_id: f.location_id,
              sort_by: "started_at",
              sort_order: "desc" as const,
            }),
          },
        }),
      ),
    refetchInterval: 30_000,
  });

  return (
    <>
      <FilterBar className="px-5 pb-3" isFiltered={Boolean(f.status || f.severity)} onClear={() => set({ status: "", severity: "" })}>
        <FilterSelect aria-label="Status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
          <option value="">Any status</option>
          {["OPEN", "INVESTIGATING", "RESOLVED", "CLOSED"].map((s) => (
            <option key={s} value={s}>
              {humanize(s)}
            </option>
          ))}
        </FilterSelect>
        <FilterSelect aria-label="Severity" value={f.severity} onChange={(e) => set({ severity: e.target.value })}>
          <option value="">Any severity</option>
          {["LOW", "MEDIUM", "HIGH", "CRITICAL"].map((s) => (
            <option key={s} value={s}>
              {humanize(s)}
            </option>
          ))}
        </FilterSelect>
      </FilterBar>
      {list.isLoading ? (
        <TableSkeleton />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : !list.data?.items.length ? (
        <EmptyState title="No excursions" description="Every monitored location is within its allowed range." icon={Thermometer} />
      ) : (
        <>
          <Table>
            <THead>
              <TR>
                <TH>Location</TH>
                <TH className="text-right">Observed</TH>
                <TH>Allowed</TH>
                <TH>Started</TH>
                <TH>Duration</TH>
                <TH>Severity</TH>
                <TH>Status</TH>
              </TR>
            </THead>
            <TBody>
              {list.data.items.map((e) => (
                <TR key={e.id} className="cursor-pointer" onClick={() => setOpen(e)}>
                  <TD className="font-mono text-xs">{locationLabel(e.storage_location_id)}</TD>
                  <TD className="text-right tabular font-medium text-destructive">{qty(e.observed_temperature, 1)} °C</TD>
                  <TD className="tabular text-xs text-muted-foreground">
                    {qty(e.allowed_minimum, 1)} to {qty(e.allowed_maximum, 1)} °C
                  </TD>
                  <TD title={dateTime(e.started_at)}>{ago(e.started_at)}</TD>
                  <TD>{e.ended_at ? duration(e.duration_seconds) : <Badge tone="danger">Ongoing</Badge>}</TD>
                  <TD>
                    <StatusBadge status={e.severity} />
                  </TD>
                  <TD>
                    <StatusBadge status={e.status} />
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
      <ExcursionDialog excursion={open} onClose={() => setOpen(null)} />
    </>
  );
}

/* ---------------------------------------------------------------- devices */

function SecretDialog({ device, onClose }: { device: Schemas["TemperatureDeviceWithSecret"] | null; onClose: () => void }) {
  const snippet = device
    ? `curl -X POST "$API/api/v1/temperature/ingest" \\
  -H "Content-Type: application/json" \\
  -H "X-Device-API-Key: ${device.api_key}" \\
  -d '{"device_identifier":"${device.device_identifier}","temperature":5.2,"unit":"C"}'`
    : "";
  return (
    <Dialog open={!!device} onOpenChange={(o) => !o && onClose()}>
      <DialogContent wide>
        <DialogHeader>
          <DialogTitle>Device API key</DialogTitle>
          <DialogDescription>Shown once. Only a hash is stored; rotate the key if it is lost.</DialogDescription>
        </DialogHeader>
        <div className="flex items-center gap-2">
          <code className="flex-1 break-all rounded-md bg-muted p-3 font-mono text-sm">{device?.api_key}</code>
          <Button
            variant="outline"
            size="icon"
            aria-label="Copy key"
            onClick={() => void navigator.clipboard.writeText(device?.api_key ?? "").then(() => toast.success("Copied"))}
          >
            <Copy />
          </Button>
        </div>
        <p className="text-sm text-muted-foreground">Sensor gateway example:</p>
        <pre className="overflow-x-auto rounded-md bg-muted p-3 font-mono text-xs">{snippet}</pre>
        <DialogFooter>
          <Button onClick={onClose}>I&apos;ve stored the key</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function DeviceForm({
  device,
  open,
  onOpenChange,
  onSecret,
}: {
  device: Device | null;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onSecret: (d: Schemas["TemperatureDeviceWithSecret"]) => void;
}) {
  const qc = useQueryClient();
  const locations = useLocationOptions();
  const [form, setForm] = useState({
    storage_location_id: "",
    device_identifier: "",
    name: "",
    min_temperature: "2",
    max_temperature: "8",
  });
  useEffect(() => {
    if (open)
      setForm(
        device
          ? {
              storage_location_id: device.storage_location_id,
              device_identifier: device.device_identifier,
              name: device.name ?? "",
              min_temperature: String(Number(device.min_temperature)),
              max_temperature: String(Number(device.max_temperature)),
            }
          : {
              storage_location_id: "",
              device_identifier: "",
              name: "",
              min_temperature: "2",
              max_temperature: "8",
            },
      );
  }, [open, device]);

  const save = useMutation({
    mutationFn: () =>
      device
        ? unwrap(
            api.PATCH("/api/v1/temperature/devices/{device_id}", {
              params: { path: { device_id: device.id } },
              body: {
                name: form.name || null,
                storage_location_id: form.storage_location_id,
                min_temperature: form.min_temperature,
                max_temperature: form.max_temperature,
                rotate_api_key: false,
              },
            }),
          )
        : unwrap(
            api.POST("/api/v1/temperature/devices", {
              body: { ...form, name: form.name || null },
            }),
          ),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: ["devices"] });
      onOpenChange(false);
      if (d.api_key) onSecret(d);
      else toast.success("Device updated");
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
            <DialogTitle>{device ? "Edit sensor" : "Register sensor"}</DialogTitle>
            <DialogDescription>Readings outside the range open an excursion and place stock at the location on hold.</DialogDescription>
          </DialogHeader>
          <Field label="Location" htmlFor="dev-loc">
            <Select
              id="dev-loc"
              value={form.storage_location_id}
              onChange={(e) => setForm({ ...form, storage_location_id: e.target.value })}
              required
            >
              <option value="">Select location…</option>
              {locations.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.label} · {humanize(l.zone)}
                </option>
              ))}
            </Select>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Device identifier" htmlFor="dev-id">
              <Input
                id="dev-id"
                value={form.device_identifier}
                disabled={!!device}
                onChange={(e) => setForm({ ...form, device_identifier: e.target.value })}
                required
              />
            </Field>
            <Field label="Display name" htmlFor="dev-name">
              <Input id="dev-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </Field>
            <Field label="Min °C" htmlFor="dev-min">
              <Input
                id="dev-min"
                type="number"
                step="0.1"
                value={form.min_temperature}
                onChange={(e) => setForm({ ...form, min_temperature: e.target.value })}
                required
              />
            </Field>
            <Field label="Max °C" htmlFor="dev-max">
              <Input
                id="dev-max"
                type="number"
                step="0.1"
                value={form.max_temperature}
                onChange={(e) => setForm({ ...form, max_temperature: e.target.value })}
                required
              />
            </Field>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending}>
              {device ? "Save" : "Register"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function DevicesTab() {
  const qc = useQueryClient();
  const { locationLabel } = useLabels();
  const canManage = useCan("temperature.manage");
  const [form, setForm] = useState<{ open: boolean; device: Device | null }>({
    open: false,
    device: null,
  });
  const [secret, setSecret] = useState<Schemas["TemperatureDeviceWithSecret"] | null>(null);
  const devices = useQuery({
    queryKey: ["devices"],
    queryFn: () => unwrap(api.GET("/api/v1/temperature/devices")),
    refetchInterval: 30_000,
  });
  const rotate = useMutation({
    mutationFn: (d: Device) =>
      unwrap(
        api.PATCH("/api/v1/temperature/devices/{device_id}", {
          params: { path: { device_id: d.id } },
          body: { rotate_api_key: true },
        }),
      ),
    onSuccess: (d) => setSecret(d),
  });
  const retire = useMutation({
    mutationFn: (d: Device) =>
      unwrap(
        api.DELETE("/api/v1/temperature/devices/{device_id}", {
          params: { path: { device_id: d.id } },
        }),
      ),
    onSuccess: () => {
      toast.success("Sensor retired");
      void qc.invalidateQueries({ queryKey: ["devices"] });
    },
  });

  return (
    <>
      {canManage && (
        <div className="flex justify-end px-5 pb-3">
          <Button size="sm" onClick={() => setForm({ open: true, device: null })}>
            <Plus /> Register sensor
          </Button>
        </div>
      )}
      {devices.isLoading ? (
        <TableSkeleton />
      ) : devices.isError ? (
        <ErrorState error={devices.error} />
      ) : !devices.data?.length ? (
        <EmptyState title="No sensors registered" />
      ) : (
        <Table>
          <THead>
            <TR>
              <TH>Sensor</TH>
              <TH>Location</TH>
              <TH>Range</TH>
              <TH className="text-right">Last reading</TH>
              <TH>Last seen</TH>
              <TH>Status</TH>
              <TH />
            </TR>
          </THead>
          <TBody>
            {devices.data.map((d) => {
              const last = d.last_reading == null ? null : Number(d.last_reading);
              const out = last != null && (last < Number(d.min_temperature) || last > Number(d.max_temperature));
              return (
                <TR key={d.id}>
                  <TD>
                    <span className="font-medium">{d.name ?? d.device_identifier}</span>
                    <span className="block font-mono text-xs text-muted-foreground">{d.device_identifier}</span>
                  </TD>
                  <TD className="font-mono text-xs">{locationLabel(d.storage_location_id)}</TD>
                  <TD className="tabular text-sm">
                    {qty(d.min_temperature, 1)} to {qty(d.max_temperature, 1)} °C
                  </TD>
                  <TD className={cn("text-right tabular", out && "font-semibold text-destructive")}>
                    {last == null ? "-" : `${qty(last, 1)} °C`}
                  </TD>
                  <TD className="text-sm">{d.last_seen_at ? ago(d.last_seen_at) : "never"}</TD>
                  <TD>
                    <StatusBadge status={d.status} />
                  </TD>
                  <TD className="whitespace-nowrap text-right">
                    {canManage && d.status !== "INACTIVE" && (
                      <>
                        <Button size="sm" variant="ghost" onClick={() => setForm({ open: true, device: d })}>
                          Edit
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => rotate.mutate(d)}
                          loading={rotate.isPending && rotate.variables?.id === d.id}
                        >
                          <KeyRound /> Rotate key
                        </Button>
                        <Button size="sm" variant="ghost" className="text-destructive" onClick={() => retire.mutate(d)}>
                          Retire
                        </Button>
                      </>
                    )}
                  </TD>
                </TR>
              );
            })}
          </TBody>
        </Table>
      )}
      <DeviceForm device={form.device} open={form.open} onOpenChange={(o) => setForm((s) => ({ ...s, open: o }))} onSecret={setSecret} />
      <SecretDialog device={secret} onClose={() => setSecret(null)} />
    </>
  );
}

/* ---------------------------------------------------------------- readings */

function ManualReading({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const locations = useLocationOptions();
  const [form, setForm] = useState({
    storage_location_id: "",
    temperature: "",
    unit: "C" as "C" | "F",
    notes: "",
  });
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/temperature/records", {
          body: { ...form, notes: form.notes || null },
        }),
      ),
    onSuccess: (r) => {
      toast[r.status === "NORMAL" ? "success" : "warning"](
        r.status === "NORMAL" ? "Reading recorded" : "Out-of-range reading: excursion opened",
      );
      for (const k of ["readings", "excursions", "devices"]) void qc.invalidateQueries({ queryKey: [k] });
      onOpenChange(false);
      setForm({
        storage_location_id: "",
        temperature: "",
        unit: "C",
        notes: "",
      });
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
            <DialogTitle>Manual temperature reading</DialogTitle>
            <DialogDescription>For locations without a sensor, or when a sensor is offline.</DialogDescription>
          </DialogHeader>
          <Field label="Location" htmlFor="mr-loc">
            <Select
              id="mr-loc"
              value={form.storage_location_id}
              onChange={(e) => setForm({ ...form, storage_location_id: e.target.value })}
              required
            >
              <option value="">Select location…</option>
              {locations.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.label} · {humanize(l.zone)}
                </option>
              ))}
            </Select>
          </Field>
          <div className="grid grid-cols-[1fr_6rem] gap-3">
            <Field label="Temperature" htmlFor="mr-t">
              <Input
                id="mr-t"
                type="number"
                step="0.1"
                value={form.temperature}
                onChange={(e) => setForm({ ...form, temperature: e.target.value })}
                required
              />
            </Field>
            <Field label="Unit" htmlFor="mr-u">
              <Select id="mr-u" value={form.unit} onChange={(e) => setForm({ ...form, unit: e.target.value as "C" | "F" })}>
                <option value="C">°C</option>
                <option value="F">°F</option>
              </Select>
            </Field>
          </div>
          <Field label="Notes" htmlFor="mr-n">
            <Textarea id="mr-n" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </Field>
          <DialogFooter>
            <Button type="submit" loading={save.isPending}>
              Record
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ReadingsTab({ f, set }: { f: typeof DEFAULTS; set: (p: Partial<typeof DEFAULTS>) => void }) {
  const locations = useLocationOptions();
  const { locationLabel } = useLabels();
  const [manual, setManual] = useState(false);
  const readings = useQuery({
    queryKey: ["readings", f.location_id, f.page],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/temperature/records", {
          params: {
            query: clean({
              location_id: f.location_id,
              page: Number(f.page),
              limit: 100,
              sort_by: "recorded_at",
              sort_order: "desc" as const,
            }),
          },
        }),
      ),
    refetchInterval: 30_000,
  });
  const chart = [...(readings.data?.items ?? [])].reverse().map((r) => ({ t: dateTime(r.recorded_at), temp: Number(r.temperature) }));

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 pb-3">
        <FilterSelect
          aria-label="Location"
          className="sm:min-w-64"
          value={f.location_id}
          onChange={(e) => set({ location_id: e.target.value })}
        >
          <option value="">All locations</option>
          {locations.map((l) => (
            <option key={l.id} value={l.id}>
              {l.label}
            </option>
          ))}
        </FilterSelect>
        <Can perm="temperature.manage">
          <Button size="sm" variant="outline" onClick={() => setManual(true)}>
            <Plus /> Manual reading
          </Button>
        </Can>
      </div>
      {f.location_id && chart.length > 0 && (
        <div className="h-64 px-5 pb-4">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={chart} margin={{ left: -10, right: 10 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis dataKey="t" tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} minTickGap={50} />
              <YAxis unit="°" tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} domain={["auto", "auto"]} />
              <Tooltip
                contentStyle={{
                  background: "var(--card)",
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                }}
              />
              <Line type="monotone" dataKey="temp" name="°C" stroke="var(--primary)" dot={false} strokeWidth={2} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
      {readings.isLoading ? (
        <TableSkeleton />
      ) : !readings.data?.items.length ? (
        <EmptyState title="No readings" />
      ) : (
        <>
          <Table>
            <THead>
              <TR>
                <TH>Recorded</TH>
                <TH>Location</TH>
                <TH className="text-right">Temperature</TH>
                <TH>Source</TH>
                <TH>Status</TH>
              </TR>
            </THead>
            <TBody>
              {readings.data.items.slice(0, 50).map((r) => (
                <TR key={r.id}>
                  <TD className="text-sm">{dateTime(r.recorded_at)}</TD>
                  <TD className="font-mono text-xs">{locationLabel(r.storage_location_id)}</TD>
                  <TD className={cn("text-right tabular", r.status !== "NORMAL" && "font-semibold text-destructive")}>
                    {qty(r.temperature, 1)} °{r.unit}
                  </TD>
                  <TD className="text-xs">{humanize(r.source)}</TD>
                  <TD>
                    <StatusBadge status={r.status} />
                  </TD>
                </TR>
              ))}
            </TBody>
          </Table>
          <Pagination
            page={readings.data.page}
            limit={readings.data.limit}
            totalPages={readings.data.total_pages}
            total={readings.data.total}
            onPage={(p) => set({ page: String(p) })}
          />
        </>
      )}
      <ManualReading open={manual} onOpenChange={setManual} />
    </>
  );
}

function ColdChainView() {
  const [f, set] = useUrlState(DEFAULTS);
  return (
    <>
      <PageHeader title="Cold chain" description="Temperature monitoring for every storage location, investigation of out-of-range readings, and sensor setup." />
      <Card>
        <CardHeader>
          <Tabs value={f.tab} onValueChange={(v) => set({ tab: v })}>
            <TabsList>
              <TabsTrigger value="excursions">Excursions</TabsTrigger>
              <TabsTrigger value="readings">Readings</TabsTrigger>
              <TabsTrigger value="devices">Sensors</TabsTrigger>
            </TabsList>
          </Tabs>
        </CardHeader>
        <CardContent className="p-0">
          {f.tab === "excursions" && <ExcursionsTab f={f} set={set} />}
          {f.tab === "readings" && <ReadingsTab f={f} set={set} />}
          {f.tab === "devices" && <DevicesTab />}
        </CardContent>
      </Card>
    </>
  );
}

export default function ColdChainPage() {
  return (
    <Suspense>
      <ColdChainView />
    </Suspense>
  );
}
