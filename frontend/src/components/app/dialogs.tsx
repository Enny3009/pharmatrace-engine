"use client";

import { FileSignature } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/form-controls";
import { ApiError } from "@/lib/api/client";
import { errorText } from "@/lib/errors";
import { useMe } from "@/lib/auth";
import { humanize } from "@/lib/utils";

export interface SignaturePayload {
  reauth_password: string;
  signature_meaning: string;
  reason: string;
}

/**
 * 21 CFR Part 11 electronic signature capture (§11.50 / §11.200):
 * shows the signer's name, the meaning of the signature, and requires password re-entry.
 * The password is sent once to the API and never stored client-side.
 */
export function SignatureDialog({
  open,
  onOpenChange,
  title,
  description,
  meanings,
  reasonLabel = "Reason / justification",
  confirmLabel = "Sign and submit",
  destructive,
  onSign,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  meanings: string[];
  reasonLabel?: string;
  confirmLabel?: string;
  destructive?: boolean;
  onSign: (payload: SignaturePayload) => Promise<unknown>;
}) {
  const { data: me } = useMe();
  const [meaning, setMeaning] = React.useState(meanings[0] ?? "");
  const [reason, setReason] = React.useState("");
  const [password, setPassword] = React.useState("");
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  React.useEffect(() => {
    if (open) {
      setMeaning(meanings[0] ?? "");
      setReason("");
      setPassword("");
      setError(null);
    }
  }, [open, meanings]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (reason.trim().length < 5) return setError("Give a reason of at least 5 characters.");
    setBusy(true);
    setError(null);
    try {
      await onSign({ reauth_password: password, signature_meaning: meaning, reason: reason.trim() });
      onOpenChange(false);
    } catch (err) {
      setPassword("");
      setError(
        err instanceof ApiError && err.code === "SIGNATURE_REAUTH_FAILED"
          ? "Password incorrect. The failed attempt has been recorded in the audit trail."
          : errorText(err),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <FileSignature className="size-5 text-primary" /> {title}
            </DialogTitle>
            <DialogDescription>{description}</DialogDescription>
          </DialogHeader>
          <div className="rounded-md border bg-muted/50 px-3 py-2 text-sm">
            Signing as <strong>{me ? `${me.first_name} ${me.last_name}` : "…"}</strong> ({me?.email}). Your name, the meaning, the time and
            a hash of the record are bound into the signature.
          </div>
          {error && (
            <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">
              {error}
            </p>
          )}
          {meanings.length > 1 && (
            <Field required label="Signature meaning" htmlFor="sig-meaning">
              <Select id="sig-meaning" value={meaning} onChange={(e) => setMeaning(e.target.value)}>
                {meanings.map((m) => (
                  <option key={m} value={m}>
                    {humanize(m)}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label={reasonLabel} htmlFor="sig-reason">
            <Textarea id="sig-reason" value={reason} onChange={(e) => setReason(e.target.value)} required />
          </Field>
          <Field label="Re-enter your password" htmlFor="sig-password">
            <Input
              id="sig-password"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="submit" variant={destructive ? "destructive" : "default"} loading={busy} disabled={!password}>
              {confirmLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** Small dialog collecting a required (or optional) comment, e.g. approve / reject / cancel. */
export function ReasonDialog({
  open,
  onOpenChange,
  title,
  description,
  label = "Comments",
  confirmLabel = "Confirm",
  destructive,
  optional,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  label?: string;
  confirmLabel?: string;
  destructive?: boolean;
  optional?: boolean;
  onConfirm: (text: string) => Promise<unknown>;
}) {
  const [text, setText] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  React.useEffect(() => {
    if (open) {
      setText("");
      setError(null);
    }
  }, [open]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onConfirm(text.trim());
      onOpenChange(false);
    } catch (err) {
      // Keep the dialog open and say why: the server's refusal is the useful part.
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            {description && <DialogDescription>{description}</DialogDescription>}
          </DialogHeader>
          <Field label={label} htmlFor="reason-text" required={!optional} hint={optional ? "Optional" : "At least 3 characters"}>
            <Textarea id="reason-text" value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          {error && (
            <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              variant={destructive ? "destructive" : "default"}
              loading={busy}
              disabled={!optional && text.trim().length < 3}
            >
              {confirmLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
