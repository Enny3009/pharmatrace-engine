"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/form-controls";
import { ApiError, api, unwrap } from "@/lib/api/client";
import { signIn } from "@/lib/auth";
import { errorText, friendlyValidationMessage } from "@/lib/errors";

const schema = z
  .object({
    organization_name: z.string().min(2, "Required"),
    legal_name: z.string().min(2, "Required"),
    license_number: z.string().min(3, "At least 3 characters"),
    admin_first_name: z.string().min(1, "Required"),
    admin_last_name: z.string().min(1, "Required"),
    admin_email: z.email("Enter a valid email"),
    admin_password: z.string().min(12, "At least 12 characters"),
    confirm: z.string(),
  })
  .refine((v) => v.admin_password === v.confirm, { path: ["confirm"], message: "Passwords do not match" });
type Values = z.infer<typeof schema>;

export default function RegisterPage() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    setError: setFieldError,
    formState: { errors, isSubmitting },
  } = useForm<Values>({ resolver: zodResolver(schema) });

  async function onSubmit({ confirm: _confirm, ...body }: Values) {
    setError(null);
    try {
      await unwrap(api.POST("/api/v1/auth/register", { body }));
      const res = await signIn(body.admin_email, body.admin_password);
      router.replace(res.ok ? "/dashboard" : "/login");
      router.refresh();
    } catch (e) {
      // Put the problem next to the field it concerns when we know which one that is.
      if (e instanceof ApiError && e.code === "EMAIL_TAKEN") {
        setFieldError("admin_email", { message: e.message });
      } else if (e instanceof ApiError && e.code === "ORGANIZATION_EXISTS") {
        setFieldError("license_number", { message: e.message });
      } else if (e instanceof ApiError && Object.keys(e.fieldErrors).length) {
        for (const [field, message] of Object.entries(e.fieldErrors)) {
          if (field in schema.shape) setFieldError(field as keyof Values, { message: friendlyValidationMessage(message) });
        }
      } else {
        setError(errorText(e));
      }
    }
  }

  const f = (name: keyof Values, label: string, type = "text", auto?: string) => (
    <Field label={label} htmlFor={name} error={errors[name]?.message}>
      <Input id={name} type={type} autoComplete={auto} aria-invalid={!!errors[name]} {...register(name)} />
    </Field>
  );

  return (
    <div className="grid gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Create an organization account</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Creates the tenant, its standard roles and your owner account.
        </p>
      </div>
      <form onSubmit={handleSubmit(onSubmit)} className="grid gap-3" noValidate>
        {error && (
          <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
            {error}
          </p>
        )}
        {f("organization_name", "Organization name")}
        {f("legal_name", "Legal entity name")}
        {f("license_number", "Regulatory licence number")}
        <div className="grid grid-cols-2 gap-3">
          {f("admin_first_name", "First name", "text", "given-name")}
          {f("admin_last_name", "Last name", "text", "family-name")}
        </div>
        {f("admin_email", "Work email", "email", "email")}
        {f("admin_password", "Password", "password", "new-password")}
        {f("confirm", "Confirm password", "password", "new-password")}
        <Button type="submit" loading={isSubmitting} className="mt-2 w-full">
          Create organization
        </Button>
      </form>
      <p className="text-center text-sm text-muted-foreground">
        Already registered?{" "}
        <Link href="/login" className="text-primary hover:underline">
          Sign in
        </Link>
      </p>
    </div>
  );
}
