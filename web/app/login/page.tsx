"use client";

import { ArrowRight, Building2, Check } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Logo } from "@/components/logo";
import { Button, Field, InlineError } from "@/components/ui";
import { ApiError, getToken, login, setToken } from "@/lib/api";
import { saveCompanies } from "@/lib/session";
import type { CompanyRef, LoginResponse } from "@/lib/types";

const DEMO = [
  { email: "vikram@saffronlane.example", role: "finance_head" },
  { email: "neha@saffronlane.example", role: "sales_manager" },
  { email: "arjun@saffronlane.example", role: "sales_exec" },
  { email: "farah@saffronlane.example", role: "accountant" },
  { email: "asha@saffronlane.example", role: "admin" },
  { email: "dev@saffronlane.example", role: "viewer" },
];
const DEMO_PASSWORD = "helmos-demo-2026";

function nextPath(): string {
  const n = new URLSearchParams(window.location.search).get("next");
  return n && n.startsWith("/") && !n.startsWith("//") ? n : "/";
}

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<LoginResponse | null>(null);

  useEffect(() => {
    if (getToken()) router.replace("/");
  }, [router]);

  function finish(res: LoginResponse) {
    setToken(res.token);
    saveCompanies(res.companies);
    router.replace(nextPath());
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await login(email.trim(), password);
      if (res.companies.length > 1) setPending(res);
      else finish(res);
    } catch (err) {
      setError(err instanceof ApiError ? (err.status === 401 ? "Wrong email or password." : err.friendly) : String(err));
    } finally {
      setBusy(false);
    }
  }

  async function pick(c: CompanyRef) {
    if (!pending) return;
    if (c.slug === pending.company.slug) return finish(pending);
    setBusy(true);
    setError(null);
    try {
      finish(await login(email.trim(), password, c.slug));
    } catch (err) {
      setError(err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="flex min-h-dvh items-center justify-center bg-bg-subtle px-4 py-10">
      <div className="grid w-full max-w-[860px] gap-6 md:grid-cols-[1fr_300px]">
        <div className="rounded-xl border border-line bg-bg p-7 md:p-9">
          <Logo className="mb-8" />
          {!pending ? (
            <form onSubmit={submit} className="space-y-4" noValidate>
              <div>
                <h1 className="text-[18px] font-semibold tracking-tight">Sign in</h1>
                <p className="mt-1 text-[13px] text-fg-muted">Your agents have been busy. Let&apos;s see what needs you.</p>
              </div>
              <Field label="Email">
                <input
                  className="input"
                  type="email"
                  autoComplete="username"
                  autoFocus
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  required
                />
              </Field>
              <Field label="Password">
                <input
                  className="input"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
              </Field>
              <InlineError>{error}</InlineError>
              <Button type="submit" variant="primary" className="w-full" loading={busy} disabled={!email || !password}>
                Continue <ArrowRight className="size-3.5" />
              </Button>
            </form>
          ) : (
            <div className="space-y-4">
              <div>
                <h1 className="text-[18px] font-semibold tracking-tight">Choose a company</h1>
                <p className="mt-1 text-[13px] text-fg-muted">You belong to more than one company.</p>
              </div>
              <ul className="divide-y divide-line overflow-hidden rounded-lg border border-line">
                {pending.companies.map((c) => (
                  <li key={c.slug}>
                    <button
                      onClick={() => pick(c)}
                      disabled={busy}
                      className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-bg-hover disabled:opacity-60"
                    >
                      <Building2 className="size-4 text-fg-subtle" />
                      <span className="flex-1">
                        <span className="block text-[13.5px] font-medium">{c.name}</span>
                        <span className="block text-[12px] text-fg-subtle">{(c.roles ?? []).join(", ") || c.slug}</span>
                      </span>
                      {c.slug === pending.company.slug ? <Check className="size-4 text-fg-subtle" /> : null}
                    </button>
                  </li>
                ))}
              </ul>
              <InlineError>{error}</InlineError>
              <Button variant="ghost" size="sm" onClick={() => setPending(null)}>
                Back
              </Button>
            </div>
          )}
        </div>

        <aside className="rounded-xl border border-dashed border-line-strong p-5 text-[12.5px]">
          <div className="font-medium">Demo company</div>
          <p className="mt-1 text-fg-muted">
            Saffron Lane Traders, synthetic data. Password for every login is <code className="rounded bg-bg-muted px-1 py-0.5 font-mono text-[11.5px]">{DEMO_PASSWORD}</code>.
          </p>
          <ul className="mt-3 space-y-0.5">
            {DEMO.map((d) => (
              <li key={d.email}>
                <button
                  type="button"
                  onClick={() => {
                    setEmail(d.email);
                    setPassword(DEMO_PASSWORD);
                    setPending(null);
                  }}
                  className="flex w-full items-center justify-between gap-2 rounded px-2 py-1.5 text-left hover:bg-bg-hover"
                >
                  <span className="truncate">{d.email.split("@")[0]}</span>
                  <span className="text-fg-subtle">{d.role.replace(/_/g, " ")}</span>
                </button>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-fg-subtle">Click a row to fill the form.</p>
        </aside>
      </div>
    </main>
  );
}
