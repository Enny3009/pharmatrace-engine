"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { PageHeader } from "@/components/app/shell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/form-controls";
import { ApiError, api, unwrap } from "@/lib/api/client";
import { errorText } from "@/lib/errors";
import { useMe } from "@/lib/auth";
import { dateTime, humanize } from "@/lib/utils";

const profileSchema = z.object({
  first_name: z.string().min(1, "Required").max(100),
  last_name: z.string().min(1, "Required").max(100),
  phone: z
    .string()
    .max(32)
    .optional()
    .refine((v) => !v || /^\+[1-9]\d{6,14}$/.test(v.replace(/[\s\-()]/g, "")), {
      message: "Use international format: a + and the country code, then the number, for example +14155550100.",
    }),
});

const passwordSchema = z
  .object({
    current_password: z.string().min(1, "Required"),
    new_password: z
      .string()
      .min(12, "At least 12 characters")
      .regex(/[a-z]/, "Add a lowercase letter")
      .regex(/[A-Z]/, "Add an uppercase letter")
      .regex(/\d/, "Add a digit")
      .regex(/[^A-Za-z0-9]/, "Add a symbol"),
    confirm: z.string(),
  })
  .refine((v) => v.new_password === v.confirm, { path: ["confirm"], message: "Passwords do not match" });

function Profile() {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const form = useForm<z.infer<typeof profileSchema>>({ resolver: zodResolver(profileSchema) });
  useEffect(() => {
    if (me) form.reset({ first_name: me.first_name, last_name: me.last_name, phone: me.phone ?? "" });
  }, [me, form]);

  const save = useMutation({
    mutationFn: (v: z.infer<typeof profileSchema>) => unwrap(api.PATCH("/api/v1/auth/me", { body: { ...v, phone: v.phone || null } })),
    onSuccess: () => {
      toast.success("Profile updated");
      void qc.invalidateQueries({ queryKey: ["auth", "me"] });
    },
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Profile</CardTitle>
        <CardDescription>Your name appears on electronic signatures and in the audit trail.</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={form.handleSubmit((v) => save.mutate(v))}>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="First name" htmlFor="pf-first" error={form.formState.errors.first_name?.message} required>
              <Input id="pf-first" {...form.register("first_name")} />
            </Field>
            <Field label="Last name" htmlFor="pf-last" error={form.formState.errors.last_name?.message} required>
              <Input id="pf-last" {...form.register("last_name")} />
            </Field>
          </div>
          <Field
            label="Mobile (for SMS alerts)"
            htmlFor="pf-phone"
            hint="International format, for example +14155550100"
            error={form.formState.errors.phone?.message}
          >
            <Input id="pf-phone" type="tel" {...form.register("phone")} />
          </Field>
          <dl className="grid gap-1 rounded-md bg-muted p-3 text-sm sm:grid-cols-[8rem_1fr]">
            <dt className="text-muted-foreground">Email</dt>
            <dd>{me?.email}</dd>
            <dt className="text-muted-foreground">Role</dt>
            <dd>{me && <Badge tone="brand">{humanize(me.role.name)}</Badge>}</dd>
            <dt className="text-muted-foreground">Organization</dt>
            <dd>{me?.organization.name}</dd>
            <dt className="text-muted-foreground">Licence number</dt>
            <dd className="font-mono text-xs leading-5">{me?.organization.license_number}</dd>
            <dt className="text-muted-foreground">Last sign-in</dt>
            <dd>{dateTime(me?.last_login_at)}</dd>
          </dl>
          <div>
            <Button type="submit" loading={save.isPending} disabled={!form.formState.isDirty}>
              Save profile
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function Password() {
  const router = useRouter();
  const form = useForm<z.infer<typeof passwordSchema>>({
    resolver: zodResolver(passwordSchema),
    defaultValues: { current_password: "", new_password: "", confirm: "" },
  });
  const change = useMutation({
    meta: { silent: true },
    mutationFn: (v: z.infer<typeof passwordSchema>) =>
      unwrap(api.POST("/api/v1/auth/change-password", { body: { current_password: v.current_password, new_password: v.new_password } })),
    onSuccess: async () => {
      toast.success("Password changed. Please sign in again.");
      await fetch("/api/auth/logout", { method: "POST" });
      router.replace("/login");
    },
    onError: (e) => {
      if (e instanceof ApiError && e.fieldErrors.new_password) form.setError("new_password", { message: e.fieldErrors.new_password });
      else form.setError("current_password", { message: errorText(e) });
    },
  });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Password</CardTitle>
        <CardDescription>Changing it signs you out of every session. Recently used passwords are rejected.</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="grid gap-4" onSubmit={form.handleSubmit((v) => change.mutate(v))}>
          <Field label="Current password" htmlFor="pw-cur" error={form.formState.errors.current_password?.message} required>
            <Input id="pw-cur" type="password" autoComplete="current-password" {...form.register("current_password")} />
          </Field>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="New password" htmlFor="pw-new" error={form.formState.errors.new_password?.message} required>
              <Input id="pw-new" type="password" autoComplete="new-password" {...form.register("new_password")} />
            </Field>
            <Field label="Confirm new password" htmlFor="pw-conf" error={form.formState.errors.confirm?.message} required>
              <Input id="pw-conf" type="password" autoComplete="new-password" {...form.register("confirm")} />
            </Field>
          </div>
          <div>
            <Button type="submit" loading={change.isPending}>
              Change password
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function Sessions() {
  const router = useRouter();
  const logoutAll = useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/auth/logout-all")),
    onSuccess: async () => {
      await fetch("/api/auth/logout", { method: "POST" });
      toast.success("Signed out of all devices");
      router.replace("/login");
    },
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Sessions</CardTitle>
        <CardDescription>Revokes every refresh token for your account, on all browsers and devices.</CardDescription>
      </CardHeader>
      <CardContent>
        <Button variant="destructive" onClick={() => logoutAll.mutate()} loading={logoutAll.isPending}>
          <LogOut /> Sign out everywhere
        </Button>
      </CardContent>
    </Card>
  );
}

export default function SettingsPage() {
  return (
    <>
      <PageHeader title="Account settings" />
      <div className="grid max-w-3xl gap-4">
        <Profile />
        <Password />
        <Sessions />
      </div>
    </>
  );
}
