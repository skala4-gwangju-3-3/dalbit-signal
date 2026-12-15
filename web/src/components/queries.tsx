"use client";
import { useState, type ReactNode } from "react";
import { QueryClientProvider, QueryClient } from "@tanstack/react-query";
export default function Queries({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: false,
            refetchIntervalInBackground: false,
            networkMode: "always",
            refetchOnWindowFocus: true,
          },
        },
      }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
