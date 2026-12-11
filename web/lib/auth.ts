"use client";

// Shared steps for the public pages: which ways in the server offers, the safe "next" path,
// and what happens once a token is in hand.
import { useEffect, useState } from "react";
import { demoLogin, getAuthProviders, getMe, googleStartUrl, setToken } from "./api";
import { saveCompanies } from "./session";
import type { AuthProviders, LoginResponse } from "./types";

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

/** Store the token and the companies the login returned, as the sign-in page always has. */
export function finishLogin(res: LoginResponse): void {
  setToken(res.token);
  saveCompanies(res.companies.length ? res.companies : [res.company]);
}

/**
 * Store a token that arrived without a login response (Google's return), then read who it
 * belongs to so the company switcher has something to show.
 */
export async function finishTokenLogin(token: string): Promise<void> {
  setToken(token);
  const me = await getMe();
  saveCompanies([{ slug: me.company.slug, name: me.company.name, roles: me.roles }]);
}

export async function signInToDemo(): Promise<void> {
  finishLogin(await demoLogin());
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
