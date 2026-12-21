"use client";

import { ArrowRight, Building2, Check } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { AuthCard, AuthFoot, AuthFrame, Divider, GoogleButton } from "@/components/auth-frame";
import { Button, Field, InlineError } from "@/components/ui";
import { ApiError, getToken, login } from "@/lib/api";
import { finishLogin, goToGoogle, nextFromLocation, signInToDemo, useProviders } from "@/lib/auth";
import type { CompanyRef, LoginResponse } from "@/lib/types";

const QUERY_ERRORS: Record<string, string> = {
  no_account: "No Helmos account uses that Google address",
  google: "Google sign-in didn't finish, try again",
};

export default function LoginPage() {
  const router = useRouter();
  const { providers } = useProviders();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState<"password" | "demo" | "google" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<LoginResponse | null>(null);

  useEffect(() => {
    if (getToken()) {
      router.replace(nextFromLocation());
      return;
    }
    const code = new URLSearchParams(window.location.search).get("error");
    if (code) setError(QUERY_ERRORS[code] ?? "Sign-in didn't finish, try again");
  }, [router]);

  function finish(res: LoginResponse) {
    finishLogin(res);
    router.replace(nextFromLocation());
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy("password");
    setError(null);
    try {
      const res = await login(email.trim(), password);
      if (res.companies.length > 1) setPending(res);
      else finish(res);
    } catch (err) {
      setError(err instanceof ApiError ? (err.status === 401 ? "Wrong email or password" : err.friendly) : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function pick(c: CompanyRef) {
    if (!pending) return;
    if (c.slug === pending.company.slug) return finish(pending);
    setBusy("password");
    setError(null);
    try {
      finish(await login(email.trim(), password, c.slug));
    } catch (err) {
      setError(err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setBusy(null);
    }
  }

  async function demo() {
    setBusy("demo");
    setError(null);
    try {
      await signInToDemo();
      router.replace(nextFromLocation());
    } catch (err) {
      setError(err instanceof ApiError ? err.friendly : String(err));
      setBusy(null);
    }
  }

  function google() {
    setBusy("google");
    goToGoogle("signin", nextFromLocation());
  }

  if (pending) {
    return (
      <AuthFrame>
        <AuthCard title="Choose a company" lead="You belong to more than one company.">
          <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line">
            {pending.companies.map((c) => (
              <li key={c.slug}>
                <button
                  onClick={() => pick(c)}
                  disabled={!!busy}
                  className="flex w-full items-center gap-3 px-4 py-3 text-left transition-colors hover:bg-bg-hover disabled:opacity-60"
                >
                  <Building2 className="size-4 shrink-0 text-fg-subtle" strokeWidth={1.5} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] font-medium">{c.name}</span>
                    <span className="block truncate text-[12px] text-fg-subtle">{(c.roles ?? []).join(", ").replace(/_/g, " ") || c.slug}</span>
                  </span>
                  {c.slug === pending.company.slug ? <Check className="size-4 text-fg-subtle" /> : null}
                </button>
              </li>
            ))}
          </ul>
          <div className="mt-4">
            <InlineError>{error}</InlineError>
          </div>
          <Button variant="ghost" size="sm" className="mt-2 -ml-2.5" onClick={() => setPending(null)}>
            Back
          </Button>
        </AuthCard>
      </AuthFrame>
    );
  }

  return (
    <AuthFrame>
      <AuthCard title="Sign in to Helmos" lead="Pick up where you left off. Your inbox shows what is waiting for you.">
        {providers?.google ? (
          <>
            <GoogleButton onClick={google} disabled={!!busy} />
            <Divider />
          </>
        ) : null}
        <form onSubmit={submit} className="space-y-4" noValidate>
          <Field label="Email">
            <input
              className="input h-10"
              type="email"
              autoComplete="username"
              autoFocus
              placeholder="mansi@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </Field>
          <label className="block">
            <span className="mb-1 flex items-baseline justify-between text-[13px] font-medium text-fg-muted">
              Password
              <Link href="/forgot-password" className="text-[12px] font-normal text-fg-subtle hover:text-fg">
                Forgot password
              </Link>
            </span>
            <input
              className="input h-10"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          <InlineError>{error}</InlineError>
          <Button type="submit" variant="primary" className="h-10 w-full" loading={busy === "password"} disabled={!email || !password || (!!busy && busy !== "password")}>
            Sign in <ArrowRight className="size-3.5" />
          </Button>
        </form>
      </AuthCard>

      <AuthFoot>
        {providers?.demo ? (
          <div className="rounded-xl border border-dashed border-line-strong px-4 py-3 text-left">
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-[13px] font-medium text-fg">Look around first</div>
                <div className="text-[12px] text-fg-subtle">A made-up trading company with four months of orders and invoices</div>
              </div>
              <Button size="sm" onClick={demo} loading={busy === "demo"} disabled={!!busy && busy !== "demo"}>
                Try the demo
              </Button>
            </div>
          </div>
        ) : null}
        {providers?.signup ? (
          <p className="pt-1">
            New to Helmos?{" "}
            <Link href="/signup" className="font-medium text-fg underline decoration-line-strong underline-offset-2 hover:decoration-accent">
              Create an account
            </Link>
          </p>
        ) : null}
      </AuthFoot>
    </AuthFrame>
  );
}
