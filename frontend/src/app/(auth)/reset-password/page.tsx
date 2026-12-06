"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/form-controls";
import { api, unwrap } from "@/lib/api/client";
import { errorText } from "@/lib/errors";

/** Serves both a password reset and an invitation (`?invite=1`): each is a single-use link. */
function ResetForm({ invite }: { invite: boolean }) {
  const router = useRouter();
  const token = useSearchParams().get("token") ?? "";
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (password.length < 12) return setError("Use at least 12 characters.");
    if (password !== confirm) return setError("Passwords do not match.");
    setBusy(true);
    setError(null);
    try {
      await unwrap(api.POST("/api/v1/auth/reset-password", { body: { token, new_password: password } }));
      router.replace(invite ? "/login?invited=1" : "/login?reset=1");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  if (!token)
    return (
      <p className="text-sm text-destructive">
        {invite
          ? "This invitation link is incomplete. Ask your administrator to resend it."
          : "This reset link is missing its token. Request a new one."}
      </p>
    );

  return (
    <form onSubmit={submit} className="grid gap-4">
      {error && (
        <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
          {error}
        </p>
      )}
      <Field
        required
        label={invite ? "Password" : "New password"}
        htmlFor="pw"
        hint={invite ? "At least 12 characters." : "At least 12 characters. All your other sessions will be signed out."}
      >
        <Input id="pw" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
      </Field>
      <Field required label={invite ? "Confirm password" : "Confirm new password"} htmlFor="pw2">
        <Input id="pw2" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
      </Field>
      <Button type="submit" loading={busy}>
        {invite ? "Set password" : "Set new password"}
      </Button>
    </form>
  );
}

function ResetPasswordView() {
  const invite = useSearchParams().get("invite") === "1";
  return (
    <div className="grid gap-6">
      <div className="grid gap-1">
        <h1 className="text-2xl font-semibold tracking-tight">{invite ? "Welcome to PharmaTrace" : "Choose a new password"}</h1>
        {invite && <p className="text-sm text-muted-foreground">Set a password to activate your account. Only you will know it.</p>}
      </div>
      <ResetForm invite={invite} />
    </div>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense>
      <ResetPasswordView />
    </Suspense>
  );
}
