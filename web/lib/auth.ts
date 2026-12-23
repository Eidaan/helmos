"use client";

// Shared steps for the public pages: which ways in the server offers, the safe "next" path,
// and the demo.
import { useEffect, useState } from "react";
import { demoLogin, getAuthProviders, googleStartUrl } from "./api";
import type { AuthProviders } from "./types";

/** Only a relative path that starts with a single "/" is followed; anything else goes home. */
export function safeNext(raw: string | null | undefined): string {
  if (!raw) return "/";
  if (!raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return "/";
  return raw;
}

/** The ?next= of the current address, checked. */
export function nextFromLocation(): string {
  if (typeof window === "undefined") return "/";
  return safeNext(new URLSearchParams(window.location.search).get("next"));
}

export async function signInToDemo(): Promise<void> {
  await demoLogin();
}

export function goToGoogle(intent: "signin" | "signup", next = "/"): void {
  window.location.assign(googleStartUrl(intent, safeNext(next)));
}

/** What to show when the server can't say: email and password only. */
export const PASSWORD_ONLY: AuthProviders = { password: true, google: false, signup: false, demo: false, password_reset_email: false };

let cached: Promise<AuthProviders | null> | null = null;

function loadProviders(): Promise<AuthProviders | null> {
  if (!cached) {
    cached = getAuthProviders().catch(() => {
      cached = null; // try again on the next page
      return null;
    });
  }
  return cached;
}

/**
 * The ways in this server offers. `providers` is null while loading; `failed` is true when the
 * call didn't work, and `providers` is then PASSWORD_ONLY.
 */
export function useProviders(): { providers: AuthProviders | null; failed: boolean } {
  const [state, setState] = useState<{ providers: AuthProviders | null; failed: boolean }>({ providers: null, failed: false });
  useEffect(() => {
    let alive = true;
    loadProviders().then((p) => {
      if (alive) setState(p ? { providers: p, failed: false } : { providers: PASSWORD_ONLY, failed: true });
    });
    return () => {
      alive = false;
    };
  }, []);
  return state;
}
