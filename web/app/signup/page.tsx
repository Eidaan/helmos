"use client";

import clsx from "clsx";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { AuthCard, AuthFoot, AuthFrame, Divider, GoogleButton, Notice } from "@/components/auth-frame";
import { Button, Field, InlineError } from "@/components/ui";
import { ApiError, getToken, signup } from "@/lib/api";
import { finishLogin, goToGoogle, useProviders } from "@/lib/auth";
import { GST_STATES } from "@/lib/format";
import type { CompanyPack, SignupIn } from "@/lib/types";

const PACKS: { value: CompanyPack; label: string; hint: string }[] = [
  { value: "trading", label: "Trading", hint: "Buy stock, sell it on to businesses" },
  { value: "retail", label: "Retail", hint: "A shop counter, many small sales" },
  { value: "manufacturing", label: "Manufacturing", hint: "Bills of materials and work orders" },
  { value: "services", label: "Services", hint: "Client projects, timesheets, milestones" },
];

const STATES = Object.entries(GST_STATES).sort((a, b) => a[1].localeCompare(b[1]));

interface GoogleTicket {
  ticket: string;
  email: string;
  name: string;
}

/** After Google returns for someone new, the address ends in #google=<ticket>&email=&name=. */
function readGoogleFragment(): GoogleTicket | null {
  const hash = window.location.hash.replace(/^#/, "");
  if (!hash) return null;
  const p = new URLSearchParams(hash);
  const ticket = p.get("google");
  if (!ticket) return null;
  return { ticket, email: p.get("email") ?? "", name: p.get("name") ?? "" };
}

export default function SignupPage() {
  const router = useRouter();
  const { providers } = useProviders();
  const [google, setGoogle] = useState<GoogleTicket | null>(null);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [company, setCompany] = useState("");
  const [pack, setPack] = useState<CompanyPack>("trading");
  const [state, setState] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [taken, setTaken] = useState(false);
  const [closed, setClosed] = useState(false);

  useEffect(() => {
    if (getToken()) {
      router.replace("/");
      return;
    }
    const g = readGoogleFragment();
    if (g) {
      setGoogle(g);
      setEmail(g.email);
      setName(g.name);
      // Keep the ticket out of the address bar and history.
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }, [router]);

  const missing = useMemo(() => {
    if (!name.trim()) return "Enter your name";
    if (!email.trim()) return "Enter your email";
    if (!google && password.length < 8) return "Choose a password of at least 8 characters";
    if (!company.trim()) return "Enter the company name";
    if (!state) return "Choose the state the company is registered in";
    return null;
  }, [name, email, password, company, state, google]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (missing) {
      setError(missing);
      return;
    }
    setBusy(true);
    setError(null);
    setFieldErrors({});
    setTaken(false);
    const body: SignupIn = {
      name: name.trim(),
      email: email.trim(),
      company_name: company.trim(),
      pack,
      state_code: state,
      ...(google ? { google_ticket: google.ticket } : { password }),
    };
    try {
      finishLogin(await signup(body));
      router.replace("/");
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) setTaken(true);
      else if (err instanceof ApiError && err.status === 404) setClosed(true);
      else if (err instanceof ApiError && err.status === 422 && err.issues.length) {
        setFieldErrors(err.fieldErrors);
        setError("Some details need a look");
      } else setError(err instanceof ApiError ? err.friendly : String(err));
      setBusy(false);
    }
  }

  if (closed || providers?.signup === false) {
    return (
      <AuthFrame>
        <AuthCard title="Sign-up is closed on this server" lead="New accounts are made by the company administrator here.">
          <Link href="/login" className="inline-flex h-10 w-full items-center justify-center rounded-lg bg-accent text-[14px] font-medium text-accent-fg transition-colors hover:bg-accent-hover">
            Sign in
          </Link>
        </AuthCard>
      </AuthFrame>
    );
  }

  return (
    <AuthFrame wide>
      <AuthCard title="Set up your company" lead="Your account, then the company whose books Helmos will keep.">
        {providers?.google && !google ? (
          <>
            <GoogleButton onClick={() => goToGoogle("signup", "/")} disabled={busy} />
            <Divider />
          </>
        ) : null}
        {google ? (
          <div className="mb-5">
            <Notice>Signing up with Google as {google.email || "your Google account"}. No password needed.</Notice>
          </div>
        ) : null}

        <form onSubmit={submit} className="space-y-6" noValidate>
          <fieldset className="space-y-4">
            <legend className="sr-only">You</legend>
            <div className="text-[13px] font-medium text-fg" aria-hidden>
              You
            </div>
            <Field label="Your name" error={fieldErrors.name}>
              <input className="input h-10" autoComplete="name" placeholder="Eidaan" value={name} onChange={(e) => setName(e.target.value)} autoFocus={!google} />
            </Field>
            <Field label="Email" error={fieldErrors.email}>
              <input
                className="input h-10"
                type="email"
                autoComplete="email"
                placeholder="eidaan@example.com"
                value={email}
                readOnly={!!google}
                onChange={(e) => setEmail(e.target.value)}
              />
            </Field>
            {!google ? (
              <Field label="Password" hint="At least 8 characters" error={fieldErrors.password}>
                <input className="input h-10" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
              </Field>
            ) : null}
          </fieldset>

          <fieldset className="space-y-4 border-t border-line pt-6">
            <legend className="sr-only">Company</legend>
            <div className="text-[13px] font-medium text-fg" aria-hidden>
              Company
            </div>
            <Field label="Company name" error={fieldErrors.company_name}>
              <input className="input h-10" autoComplete="organization" value={company} onChange={(e) => setCompany(e.target.value)} />
            </Field>
            <div>
              <span className="mb-1 block text-[13px] font-medium text-fg-muted">Business type</span>
              <div role="radiogroup" aria-label="Business type" className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {PACKS.map((p) => (
                  <label
                    key={p.value}
                    className={clsx(
                      "flex cursor-pointer items-start gap-2.5 rounded-lg border px-3 py-2.5 transition-colors",
                      pack === p.value ? "border-accent bg-accent-soft" : "border-line-strong hover:bg-bg-hover",
                    )}
                  >
                    <input type="radio" name="pack" value={p.value} checked={pack === p.value} onChange={() => setPack(p.value)} className="mt-[3px] accent-[var(--accent)]" />
                    <span className="min-w-0">
                      <span className="block text-[14px] font-medium">{p.label}</span>
                      <span className="block text-[12px] text-fg-subtle">{p.hint}</span>
                    </span>
                  </label>
                ))}
              </div>
              {fieldErrors.pack ? <span className="mt-1 block text-[12px] text-danger">{fieldErrors.pack}</span> : null}
            </div>
            <Field label="State" hint="Where the company is registered for GST. Sets CGST and SGST or IGST on invoices." error={fieldErrors.state_code}>
              <select className="input h-10" value={state} onChange={(e) => setState(e.target.value)}>
                <option value="">Choose a state</option>
                {STATES.map(([code, label]) => (
                  <option key={code} value={code}>
                    {label} ({code})
                  </option>
                ))}
              </select>
            </Field>
          </fieldset>

          {taken ? (
            <InlineError>
              An account already uses that email.{" "}
              <Link href="/login" className="font-medium underline underline-offset-2">
                Sign in instead
              </Link>
            </InlineError>
          ) : (
            <InlineError>{error}</InlineError>
          )}
          <Button type="submit" variant="primary" className="h-10 w-full" loading={busy}>
            Create account <ArrowRight className="size-3.5" />
          </Button>
        </form>
      </AuthCard>
      <AuthFoot>
        <p>
          Already have an account?{" "}
          <Link href="/login" className="font-medium text-fg underline decoration-line-strong underline-offset-2 hover:decoration-accent">
            Sign in
          </Link>
        </p>
      </AuthFoot>
    </AuthFrame>
  );
}
