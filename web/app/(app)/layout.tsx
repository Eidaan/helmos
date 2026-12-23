"use client";

import type { ReactNode } from "react";
import { LogoMark } from "@/components/logo";
import { Shell } from "@/components/shell";
import { Button, ErrorState } from "@/components/ui";
import { forgetSession } from "@/lib/api";
import { SessionProvider } from "@/lib/session";

function Splash() {
  return (
    <div className="flex min-h-dvh items-center justify-center" aria-busy="true">
      <LogoMark className="size-7 text-fg-subtle" />
    </div>
  );
}

export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <SessionProvider
      fallback={<Splash />}
      failed={(error, retry) => (
        <div className="flex min-h-dvh flex-col items-center justify-center">
          <ErrorState error={error} onRetry={retry} />
          <Button
            variant="ghost"
            size="sm"
            onClick={() => {
              forgetSession();
              window.location.href = "/login";
            }}
          >
            Sign in again
          </Button>
        </div>
      )}
    >
      <Shell>{children}</Shell>
    </SessionProvider>
  );
}
