"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/form-controls";
import { signIn } from "@/lib/auth";

const schema = z.object({
  email: z.email("Enter a valid email address"),
  password: z.string().min(1, "Password is required"),
});
type Values = z.infer<typeof schema>;

const MESSAGES: Record<string, string> = {
  INVALID_CREDENTIALS: "Email or password is incorrect.",
  ACCOUNT_LOCKED: "Too many failed attempts. This account is temporarily locked.",
  ACCOUNT_INACTIVE: "This account is deactivated. Contact your administrator.",
  RATE_LIMITED: "Too many sign-in attempts from this network. Wait a minute and try again.",
};

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const [error, setError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<Values>({ resolver: zodResolver(schema) });

  async function onSubmit(values: Values) {
    setError(null);
    const res = await signIn(values.email, values.password);
    if (res.ok) {
      const next = params.get("next");
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : "/dashboard");
      router.refresh();
      return;
    }
    const body = (await res.json().catch(() => ({}))) as { error?: { code?: string; message?: string } };
    const code = body.error?.code ?? "";
    setError(MESSAGES[code] ?? body.error?.message ?? "Sign-in failed. Please try again.");
  }

  return (
    <form onSubmit={handleSubmit(onSubmit)} className="grid gap-4" noValidate>
      {params.get("expired") && (
        <p className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">Your session ended. Please sign in again.</p>
      )}
      {params.get("invited") && (
        <p className="rounded-md border border-success/40 bg-success/10 px-3 py-2 text-sm">
          Your account is ready. Sign in with your email and new password.
        </p>
      )}
      {params.get("reset") && (
        <p className="rounded-md border border-success/40 bg-success/10 px-3 py-2 text-sm">
          Password updated. Sign in with your new password.
        </p>
      )}
      <Field label="Work email" htmlFor="email" error={errors.email?.message} required>
        <Input id="email" type="email" autoComplete="username" aria-invalid={!!errors.email} {...register("email")} />
      </Field>
      <Field label="Password" htmlFor="password" error={errors.password?.message} required>
        <Input id="password" type="password" autoComplete="current-password" aria-invalid={!!errors.password} {...register("password")} />
      </Field>
      <div className="flex justify-end">
        <Link href="/forgot-password" className="text-sm text-primary hover:underline">
          Forgot password?
        </Link>
      </div>
      {error && (
        <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}
      <Button type="submit" loading={isSubmitting} className="w-full">
        Sign in
      </Button>
    </form>
  );
}

export default function LoginPage() {
  return (
    <div className="grid gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
        <p className="mt-1 text-sm text-muted-foreground">Use your work email to sign in to your organization.</p>
      </div>
      <Suspense>
        <LoginForm />
      </Suspense>
      <p className="text-center text-sm text-muted-foreground">
        New to PharmaTrace?{" "}
        <Link href="/register" className="text-primary hover:underline">
          Create an organization account
        </Link>
      </p>
    </div>
  );
}
