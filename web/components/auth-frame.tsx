"use client";

import clsx from "clsx";
import Link from "next/link";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { LogoMark } from "./logo";

/** The page around sign-in, sign-up and password forms: the mark, one column, a quiet foot. */
export function AuthFrame({ children, wide }: { children: ReactNode; wide?: boolean }) {
  return (
    <div className="flex min-h-dvh flex-col bg-bg-subtle">
      <header className="mx-auto flex h-16 w-full max-w-[1120px] items-center px-5 md:px-8">
        <Link href="/welcome" className="flex items-center gap-2 rounded-md" aria-label="Helmos home">
          <LogoMark />
          <span className="text-[17px] font-medium">Helmos</span>
        </Link>
      </header>
      <main className={clsx("mx-auto flex w-full flex-1 flex-col justify-center px-4 pt-4 pb-16", wide ? "max-w-[520px]" : "max-w-[400px]")}>
        {children}
      </main>
      <footer className="mx-auto flex w-full max-w-[1120px] items-center justify-between gap-4 px-5 pb-6 text-[12px] text-fg-subtle md:px-8">
        <span>Open source, Apache-2.0</span>
        <a href="https://github.com/Eidaan/helmos" className="hover:text-fg" rel="noreferrer">
          Source on GitHub
        </a>
      </footer>
    </div>
  );
}

export function AuthCard({ title, lead, children }: { title: string; lead?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-line bg-bg p-6 anim-rise md:p-8">
      <h1 className="text-[20px] leading-7 font-medium">{title}</h1>
      {lead ? <p className="mt-1 text-[14px] text-fg-muted">{lead}</p> : null}
      <div className="mt-6">{children}</div>
    </section>
  );
}

/** A quiet line of text under the card, like "New to Helmos? Create an account". */
export function AuthFoot({ children }: { children: ReactNode }) {
  return <div className="mt-5 space-y-2 text-center text-[13px] text-fg-muted">{children}</div>;
}

export function Divider({ children = "or" }: { children?: ReactNode }) {
  return (
    <div className="my-5 flex items-center gap-3 text-[12px] text-fg-subtle" role="separator">
      <span className="h-px flex-1 bg-line" />
      {children}
      <span className="h-px flex-1 bg-line" />
    </div>
  );
}

/** A note on the page that isn't an error, like a sent reset link. */
export function Notice({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "ok" | "warn" }) {
  return (
    <div
      role="status"
      className={clsx(
        "rounded-lg border px-3 py-2.5 text-[13px]",
        tone === "neutral" && "border-line bg-bg-subtle text-fg-muted",
        tone === "ok" && "border-ok/25 bg-ok-soft text-fg",
        tone === "warn" && "border-warn/25 bg-warn-soft text-fg",
      )}
    >
      {children}
    </div>
  );
}

function GoogleMark() {
  return (
    <svg viewBox="0 0 18 18" className="size-4" aria-hidden>
      <path fill="#4285F4" d="M17.64 9.2c0-.64-.06-1.25-.16-1.84H9v3.48h4.84a4.14 4.14 0 0 1-1.8 2.72v2.26h2.92c1.7-1.57 2.68-3.88 2.68-6.62Z" />
      <path fill="#34A853" d="M9 18c2.43 0 4.47-.8 5.96-2.18l-2.92-2.26c-.8.54-1.84.86-3.04.86-2.34 0-4.32-1.58-5.03-3.7H.96v2.33A9 9 0 0 0 9 18Z" />
      <path fill="#FBBC05" d="M3.97 10.72A5.4 5.4 0 0 1 3.68 9c0-.6.1-1.18.29-1.72V4.95H.96A9 9 0 0 0 0 9c0 1.45.35 2.83.96 4.05l3.01-2.33Z" />
      <path fill="#EA4335" d="M9 3.58c1.32 0 2.5.45 3.44 1.35l2.58-2.58A9 9 0 0 0 .96 4.95l3.01 2.33C4.68 5.16 6.66 3.58 9 3.58Z" />
    </svg>
  );
}

export function GoogleButton({ children = "Continue with Google", className, ...rest }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      className={clsx(
        "inline-flex h-10 w-full items-center justify-center gap-2.5 rounded-lg border border-line-strong bg-bg text-[14px] font-medium text-fg transition-[background-color,transform] duration-150 hover:bg-bg-hover active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...rest}
    >
      <GoogleMark />
      {children}
    </button>
  );
}
