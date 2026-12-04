"use client";

import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "next-themes";
import * as React from "react";
import { Toaster, toast } from "sonner";

import { ApiError } from "@/lib/api/client";
import { describeError } from "@/lib/errors";

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        refetchOnWindowFocus: true,
        // Never retry client errors (403/404/409...): they will not fix themselves.
        retry: (failureCount, error) =>
          !(error instanceof ApiError && error.status >= 400 && error.status < 500) && failureCount < 2,
      },
    },
    queryCache: new QueryCache(),
    mutationCache: new MutationCache({
      // Central error toast for every mutation unless the caller handles it itself.
      onError: (error, _vars, _ctx, mutation) => {
        if (mutation.options.meta?.silent) return;
        const { title, description } = describeError(error);
        toast.error(title, { description, duration: 7000 });
      },
    }),
  });
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = React.useState(makeQueryClient);
  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <QueryClientProvider client={client}>
        {children}
        {/* Bottom-right, out of the way of page headers; closes by itself (errors stay a little longer). */}
        <Toaster position="bottom-right" duration={4000} toastOptions={{ classNames: { error: "!text-destructive" } }} />

      </QueryClientProvider>
    </ThemeProvider>
  );
}

declare module "@tanstack/react-query" {
  interface Register {
    mutationMeta: { silent?: boolean };
  }
}
