"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { AuthCard, AuthFoot, AuthFrame, Notice } from "@/components/auth-frame";
import { Button, Field, InlineError } from "@/components/ui";
import { ApiError, forgotPassword } from "@/lib/api";
import { useProviders } from "@/lib/auth";

export default function ForgotPasswordPage() {
  const { providers, failed } = useProviders();
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await forgotPassword(email.trim());
      setSent(true);
    } catch (err) {
      // The answer never says whether the address has an account; only a broken request shows here.
      if (err instanceof ApiError && err.status === 0) setError(err.friendly);
      else setSent(true);
    } finally {
      setBusy(false);
    }
  }

  const noEmail = providers !== null && !failed && !providers.password_reset_email;

  return (
    <AuthFrame>
      {noEmail ? (
        <AuthCard title="Reset your password">
          <Notice tone="warn">
            Resetting a password needs email set up on this server, and it isn&apos;t yet. Ask your company administrator to set a new password for you.
          </Notice>
        </AuthCard>
      ) : (
        <AuthCard title="Reset your password" lead="Enter the email you sign in with and we'll send a link to choose a new password.">
          {sent ? (
            <Notice tone="ok">If an account uses that address, a reset link is on its way.</Notice>
          ) : (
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
                />
              </Field>
              <InlineError>{error}</InlineError>
              <Button type="submit" variant="primary" className="h-10 w-full" loading={busy} disabled={!email.trim() || providers === null}>
                Send reset link
              </Button>
            </form>
          )}
        </AuthCard>
      )}
      <AuthFoot>
        <Link href="/login" className="hover:text-fg">
          Back to sign in
        </Link>
      </AuthFoot>
    </AuthFrame>
  );
}
