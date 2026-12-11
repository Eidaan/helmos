"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { AuthCard, AuthFoot, AuthFrame, Notice } from "@/components/auth-frame";
import { Button, Field, InlineError } from "@/components/ui";
import { ApiError, resetPassword } from "@/lib/api";

const MIN = 8;

export default function ResetPasswordPage() {
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);

  useEffect(() => {
    setToken(new URLSearchParams(window.location.search).get("token"));
  }, []);

  const mismatch = again.length > 0 && again !== password;

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    if (password.length < MIN) return setError(`Choose a password of at least ${MIN} characters`);
    if (password !== again) return setError("The two passwords don't match");
    setBusy(true);
    setError(null);
    try {
      await resetPassword(token, password);
      setDone(true);
    } catch (err) {
      if (err instanceof ApiError && [400, 404, 410].includes(err.status)) setExpired(true);
      else setError(err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setBusy(false);
    }
  }

  const signIn = (
    <Link href="/login" className="inline-flex h-10 w-full items-center justify-center rounded-lg bg-accent text-[14px] font-medium text-accent-fg transition-colors hover:bg-accent-hover">
      Sign in
    </Link>
  );

  let body;
  if (token === undefined) body = null;
  else if (done) {
    body = (
      <AuthCard title="Password changed">
        <p className="mb-5 text-[14px] text-fg-muted">Sign in with your new password.</p>
        {signIn}
      </AuthCard>
    );
  } else if (!token || expired) {
    body = (
      <AuthCard title={token ? "This link has expired" : "This link is incomplete"}>
        <Notice tone="warn">{token ? "Reset links work once and for a short time. Ask for a new one." : "Open the link from the email again, or ask for a new one."}</Notice>
        <Link href="/forgot-password" className="mt-5 inline-flex h-10 w-full items-center justify-center rounded-lg border border-line-strong text-[14px] font-medium transition-colors hover:bg-bg-hover">
          Send a new link
        </Link>
      </AuthCard>
    );
  } else {
    body = (
      <AuthCard title="Choose a new password">
        <form onSubmit={submit} className="space-y-4" noValidate>
          <Field label="New password" hint={`At least ${MIN} characters`}>
            <input className="input h-10" type="password" autoComplete="new-password" autoFocus value={password} onChange={(e) => setPassword(e.target.value)} />
          </Field>
          <Field label="New password again" error={mismatch ? "Doesn't match the first one" : undefined}>
            <input
              className="input h-10"
              type="password"
              autoComplete="new-password"
              aria-invalid={mismatch}
              value={again}
              onChange={(e) => setAgain(e.target.value)}
            />
          </Field>
          <InlineError>{error}</InlineError>
          <Button type="submit" variant="primary" className="h-10 w-full" loading={busy} disabled={!password || !again}>
            Change password
          </Button>
        </form>
      </AuthCard>
    );
  }

  return (
    <AuthFrame>
      {body}
      {!done ? (
        <AuthFoot>
          <Link href="/login" className="hover:text-fg">
            Back to sign in
          </Link>
        </AuthFoot>
      ) : null}
    </AuthFrame>
  );
}
