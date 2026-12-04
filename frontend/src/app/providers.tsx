"use client";

import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "next-themes";
import * as React from "react";
import { Toaster, toast } from "sonner";

import { ApiError } from "@/lib/api/client";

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
        if (error instanceof ApiError) {
          toast.error(error.message, {
            description: `${error.code}${error.requestId ? ` · request ${error.requestId.slice(0, 8)}` : ""}`,
          });
        } else {
          toast.error("Request failed. Check your connection and try again.");
        }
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
        <Toaster richColors closeButton position="top-right" />
      </QueryClientProvider>
    </ThemeProvider>
  );
}

declare module "@tanstack/react-query" {
  interface Register {
    mutationMeta: { silent?: boolean };
  }
}
