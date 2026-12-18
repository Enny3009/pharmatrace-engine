"use client";

import { AlertTriangle } from "lucide-react";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";

/** Route-level error boundary: keeps the shell usable when one screen crashes. */
export default function AppError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <div role="alert" className="grid place-items-center gap-3 py-24 text-center">
      <AlertTriangle className="size-8 text-destructive" />
      <h2 className="text-lg font-semibold">This screen hit an unexpected error</h2>
      <p className="max-w-md text-sm text-muted-foreground">
        Nothing was saved by the failed action. Try again; if it keeps happening, share the reference below with support.
      </p>
      {error.digest && <code className="text-xs text-muted-foreground">ref {error.digest}</code>}
      <Button onClick={reset}>Try again</Button>
    </div>
  );
}
