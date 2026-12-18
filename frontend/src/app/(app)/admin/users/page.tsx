"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, MoreHorizontal, Plus, ShieldCheck } from "lucide-react";
import { Suspense, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { ReasonDialog } from "@/components/app/dialogs";
import { PageHeader } from "@/components/app/shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Select } from "@/components/ui/form-controls";
import { FilterBar, FilterSelect, SearchInput } from "@/components/ui/filter-bar";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/menus";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/menus";
import { EmptyState, ErrorState, Pagination, Skeleton, TBody, TD, TH, THead, TR, Table, TableSkeleton } from "@/components/ui/table";
import { type Schemas, api, unwrap } from "@/lib/api/client";
import { useCan, useMe } from "@/lib/auth";
import { clean, useUrlState } from "@/lib/hooks";
import { ago, cn, humanize } from "@/lib/utils";

type User = Schemas["UserRead"];
type Role = Schemas["RoleDetail"];
const DEFAULTS = { tab: "users", page: "1", search: "", role: "", active: "" };

function useRoles() {
  return useQuery({
    queryKey: ["roles"],
    queryFn: () => unwrap(api.GET("/api/v1/roles")),
    staleTime: 60_000,
  });
}

/* ---------------------------------------------------------------- users */

function NewUser({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const qc = useQueryClient();
  const roles = useRoles();
  const blank = {
    email: "",
    first_name: "",
    last_name: "",
    phone: "",
    role_name: "WAREHOUSE_STAFF",
  };
  const [form, setForm] = useState(blank);
  useEffect(() => {
    if (open) setForm(blank);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const create = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/users", {
          body: { ...form, phone: form.phone || null },
        }),
      ),
    onSuccess: (u) => {
      toast.success(`Invitation sent to ${u.email}`, {
        description: `${u.first_name} joins as ${humanize(u.role.name)} once they set a password.`,
      });
      void qc.invalidateQueries({ queryKey: ["users"] });
      void qc.invalidateQueries({ queryKey: ["lookup", "users"] });
      onOpenChange(false);
    },
  });
  const bind = (k: keyof typeof blank) => ({
    id: `u-${k}`,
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
            create.mutate();
          }}
        >
          <DialogHeader>
            <DialogTitle>Invite user</DialogTitle>
            <DialogDescription>
              They get an email with a link to set their own password. The link works once and expires after 72 hours.
            </DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-3">
            <Field label="First name" htmlFor="u-first_name">
              <Input {...bind("first_name")} required />
            </Field>
            <Field label="Last name" htmlFor="u-last_name">
              <Input {...bind("last_name")} required />
            </Field>
          </div>
          <Field label="Work email" htmlFor="u-email">
            <Input type="email" autoComplete="off" {...bind("email")} required />
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Phone (for SMS alerts)" htmlFor="u-phone">
              <Input type="tel" {...bind("phone")} placeholder="+1…" />
            </Field>
            <Field required label="Role" htmlFor="u-role_name">
              <Select {...bind("role_name")}>
                {roles.data?.map((r) => (
                  <option key={r.id} value={r.name}>
                    {humanize(r.name)}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={create.isPending}>
              Send invitation
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function UsersTab({ f, set }: { f: typeof DEFAULTS; set: (p: Partial<typeof DEFAULTS>) => void }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const roles = useRoles();
  const canManage = useCan("user.manage");
  const [creating, setCreating] = useState(false);
  const [statusFor, setStatusFor] = useState<User | null>(null);

  const list = useQuery({
    queryKey: ["users", f.search, f.role, f.active, f.page],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/users", {
          params: {
            query: clean({
              page: Number(f.page),
              limit: 25,
              search: f.search,
              role: f.role,
              is_active: f.active === "" ? undefined : f.active === "true",
              sort_by: "last_name",
              sort_order: "asc" as const,
            }),
          },
        }),
      ),
  });

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["users"] });
    void qc.invalidateQueries({ queryKey: ["lookup", "users"] });
    void qc.invalidateQueries({ queryKey: ["roles"] });
  };
  const resend = useMutation({
    mutationFn: (user: User) => unwrap(api.POST("/api/v1/users/{user_id}/resend-invite", { params: { path: { user_id: user.id } } })),
    onSuccess: (u) => toast.success(`A new invitation was sent to ${u.email}`),
  });
  const changeRole = useMutation({
    mutationFn: ({ user, role }: { user: User; role: string }) =>
      unwrap(
        api.PATCH("/api/v1/users/{user_id}/role", {
          params: { path: { user_id: user.id } },
          body: { role_name: role },
        }),
      ),
    onSuccess: (u) => {
      toast.success(`${u.first_name} is now ${humanize(u.role.name)}; their sessions were revoked`);
      refresh();
    },
  });

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 pb-3">
        <FilterBar
          className="flex-1"
          isFiltered={Boolean(f.search || f.role || f.active)}
          onClear={() => set({ search: "", role: "", active: "" })}
        >
          <SearchInput label="Search users" placeholder="Search name or email…" value={f.search} onSearch={(v) => set({ search: v })} />
          <FilterSelect aria-label="Role" value={f.role} onChange={(e) => set({ role: e.target.value })}>
            <option value="">All roles</option>
            {roles.data?.map((r) => (
              <option key={r.id} value={r.name}>
                {humanize(r.name)}
              </option>
            ))}
          </FilterSelect>
          <FilterSelect aria-label="Status" value={f.active} onChange={(e) => set({ active: e.target.value })}>
            <option value="">Any status</option>
            <option value="true">Active</option>
            <option value="false">Deactivated</option>
          </FilterSelect>
        </FilterBar>
        {canManage && (
          <Button onClick={() => setCreating(true)}>
            <Plus /> Invite user
          </Button>
        )}
      </div>
      {list.isLoading ? (
        <TableSkeleton />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} />
      ) : !list.data?.items.length ? (
        <EmptyState title="No users" />
      ) : (
        <>
          <Table>
            <THead>
              <TR>
                <TH>User</TH>
                <TH>Role</TH>
                <TH>Last sign-in</TH>
                <TH>Status</TH>
                <TH />
              </TR>
            </THead>
            <TBody>
              {list.data.items.map((u) => {
                const self = u.id === me?.id;
                const locked = u.locked_until && new Date(u.locked_until) > new Date();
                return (
                  <TR key={u.id} className={cn(!u.is_active && "opacity-60")}>
                    <TD>
                      <span className="font-medium">
                        {u.first_name} {u.last_name}
                      </span>
                      {self && <Badge className="ml-2">You</Badge>}
                      <span className="block text-xs text-muted-foreground">{u.email}</span>
                    </TD>
                    <TD>
                      <Badge tone="brand">{humanize(u.role.name)}</Badge>
                    </TD>
                    <TD className="text-sm">{u.last_login_at ? ago(u.last_login_at) : "never"}</TD>
                    <TD>
                      {!u.is_active ? (
                        <Badge>Deactivated</Badge>
                      ) : !u.last_login_at ? (
                        <Badge tone="warning">Invited</Badge>
                      ) : locked ? (
                        <Badge tone="danger" className="gap-1">
                          <Lock className="size-3" /> locked
                        </Badge>
                      ) : (
                        <Badge tone="success">Active</Badge>
                      )}
                    </TD>
                    <TD className="text-right">
                      {canManage && !self && (
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="icon" aria-label={`Actions for ${u.email}`}>
                              <MoreHorizontal />
                            </Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end" className="max-h-80 overflow-y-auto">
                            <DropdownMenuLabel>Change role</DropdownMenuLabel>
                            {roles.data
                              ?.filter((r) => r.name !== u.role.name)
                              .map((r) => (
                                <DropdownMenuItem key={r.id} onSelect={() => changeRole.mutate({ user: u, role: r.name })}>
                                  {humanize(r.name)}
                                </DropdownMenuItem>
                              ))}
                            <DropdownMenuSeparator />
                            {u.is_active && !u.last_login_at && (
                              <DropdownMenuItem onSelect={() => resend.mutate(u)}>Resend invitation</DropdownMenuItem>
                            )}
                            <DropdownMenuItem className={u.is_active ? "text-destructive" : undefined} onSelect={() => setStatusFor(u)}>
                              {u.is_active ? "Deactivate" : "Reactivate"}
                            </DropdownMenuItem>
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
      <NewUser open={creating} onOpenChange={setCreating} />
      <ReasonDialog
        open={!!statusFor}
        onOpenChange={(o) => !o && setStatusFor(null)}
        title={statusFor?.is_active ? `Deactivate ${statusFor.email}` : `Reactivate ${statusFor?.email ?? ""}`}
        description={statusFor?.is_active ? "Signs the user out everywhere and blocks sign-in. Their audit history is kept." : undefined}
        label="Reason"
        destructive={statusFor?.is_active}
        confirmLabel={statusFor?.is_active ? "Deactivate" : "Reactivate"}
        onConfirm={async (reason) => {
          await unwrap(
            api.PATCH("/api/v1/users/{user_id}/status", {
              params: { path: { user_id: statusFor!.id } },
              body: { is_active: !statusFor!.is_active, reason },
            }),
          );
          toast.success("User status updated");
          refresh();
        }}
      />
    </>
  );
}

/* ---------------------------------------------------------------- roles */

function RolesTab() {
  const qc = useQueryClient();
  const roles = useRoles();
  const canManage = useCan("role.manage");
  const permissions = useQuery({
    queryKey: ["permissions"],
    queryFn: () => unwrap(api.GET("/api/v1/permissions")),
    staleTime: Infinity,
  });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [draft, setDraft] = useState<Set<string>>(new Set());
  const [creating, setCreating] = useState(false);
  const [newRole, setNewRole] = useState({ name: "", description: "" });

  const selected = roles.data?.find((r) => r.id === selectedId) ?? roles.data?.[0];
  useEffect(() => {
    if (selected) setDraft(new Set(selected.permissions));
  }, [selected]);

  const groups = useMemo(() => {
    const out = new Map<string, Schemas["PermissionRead"][]>();
    for (const p of permissions.data ?? []) {
      const g = p.name.split(".")[0]!;
      out.set(g, [...(out.get(g) ?? []), p]);
    }
    return [...out.entries()];
  }, [permissions.data]);

  const dirty = selected && (draft.size !== selected.permissions.length || selected.permissions.some((p) => !draft.has(p)));
  const editable = canManage && selected && !selected.is_system;

  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PUT("/api/v1/roles/{role_id}/permissions", {
          params: { path: { role_id: selected!.id } },
          body: { permissions: [...draft].sort() },
        }),
      ),
    onSuccess: () => {
      toast.success("Permissions saved; affected users must sign in again");
      void qc.invalidateQueries({ queryKey: ["roles"] });
    },
  });
  const create = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/v1/roles", {
          body: {
            name: newRole.name.toUpperCase().replace(/\s+/g, "_"),
            description: newRole.description || null,
            permissions: [],
          },
        }),
      ),
    onSuccess: (r: Role) => {
      toast.success(`Role ${r.name} created`);
      setCreating(false);
      setNewRole({ name: "", description: "" });
      setSelectedId(r.id);
      void qc.invalidateQueries({ queryKey: ["roles"] });
    },
  });
  const remove = useMutation({
    mutationFn: (r: Role) =>
      unwrap(
        api.DELETE("/api/v1/roles/{role_id}", {
          params: { path: { role_id: r.id } },
        }),
      ),
    onSuccess: () => {
      toast.success("Role deleted");
      setSelectedId(null);
      void qc.invalidateQueries({ queryKey: ["roles"] });
    },
  });

  if (roles.isLoading) return <Skeleton className="m-5 h-64" />;
  return (
    <div className="grid gap-4 px-5 pb-5 lg:grid-cols-[16rem_1fr]">
      <div className="grid content-start gap-1">
        {roles.data?.map((r) => (
          <button
            key={r.id}
            type="button"
            onClick={() => setSelectedId(r.id)}
            className={cn(
              "flex items-center justify-between rounded-md px-3 py-2 text-left text-sm hover:bg-accent",
              selected?.id === r.id && "bg-accent font-medium",
            )}
          >
            <span>{humanize(r.name)}</span>
            <span className="text-xs text-muted-foreground">{r.user_count}</span>
          </button>
        ))}
        {canManage && (
          <Button variant="outline" size="sm" className="mt-2" onClick={() => setCreating(true)}>
            <Plus /> Custom role
          </Button>
        )}
      </div>
      {selected && (
        <Card>
          <CardHeader className="flex-row items-start justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2">
                {humanize(selected.name)} {selected.is_system && <Badge>Built-in</Badge>}
              </CardTitle>
              <CardDescription>
                {selected.description ?? "No description"} · {selected.user_count} user{selected.user_count === 1 ? "" : "s"} · {draft.size}{" "}
                permissions
              </CardDescription>
            </div>
            {editable && (
              <div className="flex gap-2">
                <Button
                  variant="ghost"
                  className="text-destructive"
                  disabled={selected.user_count > 0}
                  onClick={() => remove.mutate(selected)}
                >
                  Delete
                </Button>
                <Button disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}>
                  Save
                </Button>
              </div>
            )}
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {selected.is_system && (
              <p className="flex items-center gap-2 text-sm text-muted-foreground sm:col-span-2 xl:col-span-3">
                <ShieldCheck className="size-4" /> Built-in roles are read-only. Create a custom role to tailor permissions.
              </p>
            )}
            {groups.map(([group, perms]) => (
              <fieldset key={group} className="rounded-md border p-3">
                <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{humanize(group)}</legend>
                <div className="grid gap-1.5">
                  {perms.map((p) => (
                    <label key={p.name} className="flex items-start gap-2 text-sm" title={p.name}>
                      <input
                        type="checkbox"
                        className="mt-0.5 size-4 accent-[var(--primary)]"
                        checked={draft.has(p.name)}
                        disabled={!editable}
                        onChange={(e) => {
                          const next = new Set(draft);
                          if (e.target.checked) next.add(p.name);
                          else next.delete(p.name);
                          setDraft(next);
                        }}
                      />
                      <span>
                        {p.description ?? p.name}
                        <span className="block font-mono text-[11px] text-muted-foreground">{p.name}</span>
                      </span>
                    </label>
                  ))}
                </div>
              </fieldset>
            ))}
          </CardContent>
        </Card>
      )}
      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent>
          <form
            className="grid gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              create.mutate();
            }}
          >
            <DialogHeader>
              <DialogTitle>New custom role</DialogTitle>
              <DialogDescription>Starts with no permissions; grant them after creating it.</DialogDescription>
            </DialogHeader>
            <Field label="Name" htmlFor="r-name" hint="Stored in UPPER_SNAKE_CASE.">
              <Input id="r-name" value={newRole.name} onChange={(e) => setNewRole({ ...newRole, name: e.target.value })} required />
            </Field>
            <Field label="Description" htmlFor="r-desc">
              <Input id="r-desc" value={newRole.description} onChange={(e) => setNewRole({ ...newRole, description: e.target.value })} />
            </Field>
            <DialogFooter>
              <Button type="submit" loading={create.isPending}>
                Create role
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function UsersView() {
  const [f, set] = useUrlState(DEFAULTS);
  const canReadRoles = useCan("role.read");
  return (
    <>
      <PageHeader title="Users & roles" description="Who can sign in, and what each role is allowed to do." />
      <Card>
        <CardHeader>
          <Tabs value={f.tab} onValueChange={(v) => set({ tab: v })}>
            <TabsList>
              <TabsTrigger value="users">Users</TabsTrigger>
              {canReadRoles && <TabsTrigger value="roles">Roles & permissions</TabsTrigger>}
            </TabsList>
          </Tabs>
        </CardHeader>
        <CardContent className="p-0">{f.tab === "roles" && canReadRoles ? <RolesTab /> : <UsersTab f={f} set={set} />}</CardContent>
      </Card>
    </>
  );
}

export default function UsersPage() {
  return (
    <Suspense>
      <UsersView />
    </Suspense>
  );
}
