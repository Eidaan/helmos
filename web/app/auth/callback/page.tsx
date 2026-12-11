"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { AuthCard, AuthFrame } from "@/components/auth-frame";
import { LogoMark } from "@/components/logo";
import { InlineError } from "@/components/ui";
import { ApiError, setToken } from "@/lib/api";
import { finishTokenLogin, safeNext } from "@/lib/auth";

/** Where Google sign-in lands: /auth/callback#token=...&next=... */
export default function AuthCallbackPage() {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const ran = useRef(false);

  useEffect(() => {
    if (ran.current) return; // strict mode runs effects twice in development
    ran.current = true;
    const p = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const token = p.get("token");
    const next = safeNext(p.get("next"));
    // The token never stays in the address bar or the history.
    window.history.replaceState(null, "", window.location.pathname);
    if (!token) {
      setError("The sign-in link had no token in it.");
      return;
    }
    finishTokenLogin(token)
      .then(() => router.replace(next))
      .catch((err: unknown) => {
        setToken(null);
        setError(err instanceof ApiError ? err.friendly : String(err));
      });
  }, [router]);

  if (!error) {
    return (
      <div className="flex min-h-dvh items-center justify-center" aria-busy="true" aria-label="Signing in">
        <LogoMark className="size-7 text-fg-subtle" />
      </div>
    );
  }

  return (
    <AuthFrame>
      <AuthCard title="Sign-in didn't finish">
        <InlineError>{error}</InlineError>
        <Link href="/login" className="mt-5 inline-flex h-10 w-full items-center justify-center rounded-lg bg-accent text-[14px] font-medium text-accent-fg transition-colors hover:bg-accent-hover">
          Back to sign in
        </Link>
      </AuthCard>
    </AuthFrame>
  );
}
