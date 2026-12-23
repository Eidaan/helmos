"use client";

import clsx from "clsx";
import { ArrowRight, Loader2, Monitor, Moon, Sun } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { useTheme, type ThemePref } from "@/components/theme";
import { useToast } from "@/components/toast";
import { ApiError, isSignedIn } from "@/lib/api";
import { signInToDemo, useProviders } from "@/lib/auth";

const primary =
  "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg bg-accent font-medium whitespace-nowrap text-accent-fg transition-[background-color,transform] duration-150 hover:bg-accent-hover active:scale-[0.98] disabled:opacity-60";
const secondary =
  "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg border border-line-strong bg-bg font-medium whitespace-nowrap text-fg transition-[background-color,transform] duration-150 hover:bg-bg-hover active:scale-[0.98]";

/** Who the visitor is and what the server offers, for the landing page's buttons. */
function useEntry() {
  const router = useRouter();
  const toast = useToast();
  const { providers } = useProviders();
  const [signedIn, setSignedIn] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => setSignedIn(isSignedIn()), []);

  async function demo() {
    setBusy(true);
    try {
      await signInToDemo();
      router.push("/");
    } catch (err) {
      setBusy(false);
      toast.error("The demo didn't open", err instanceof ApiError ? err.friendly : String(err));
    }
  }

  // Until the server answers, assume the demo is on, which is how a hosted link is set up.
  const demoOn = providers ? providers.demo : true;
  return { signedIn, demoOn, busy, demo };
}

function Primary({ size, entry }: { size: "md" | "lg"; entry: ReturnType<typeof useEntry> }) {
  const cls = clsx(primary, size === "lg" ? "h-11 px-5 text-[15px]" : "h-9 px-3.5 text-[14px]");
  if (entry.signedIn)
    return (
      <Link href="/" className={cls}>
        Open Helmos <ArrowRight className="size-3.5" />
      </Link>
    );
  if (!entry.demoOn)
    return (
      <Link href="/login" className={cls}>
        Sign in
      </Link>
    );
  return (
    <button type="button" onClick={entry.demo} disabled={entry.busy} className={cls}>
      {entry.busy ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : null}
      Try the demo
    </button>
  );
}

export function NavActions() {
  const entry = useEntry();
  return (
    <div className="flex items-center gap-4">
      {!entry.signedIn && entry.demoOn ? (
        <Link href="/login" className="text-[14px] text-fg-muted transition-colors hover:text-fg">
          Sign in
        </Link>
      ) : null}
      <Primary size="md" entry={entry} />
    </div>
  );
}

export function HeroActions() {
  const entry = useEntry();
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Primary size="lg" entry={entry} />
      <a href="https://github.com/Eidaan/helmos" rel="noreferrer" className={clsx(secondary, "h-11 px-5 text-[15px]")}>
        Read the code
      </a>
    </div>
  );
}

const THEMES: { value: ThemePref; label: string; icon: typeof Sun }[] = [
  { value: "system", label: "Match the system", icon: Monitor },
  { value: "light", label: "Light", icon: Sun },
  { value: "dark", label: "Dark", icon: Moon },
];

export function ThemeSwitch() {
  const { pref, setPref } = useTheme();
  return (
    <div className="inline-flex items-center gap-0.5 rounded-lg border border-line p-0.5" role="group" aria-label="Theme">
      {THEMES.map((t) => (
        <button
          key={t.value}
          type="button"
          title={t.label}
          aria-label={t.label}
          aria-pressed={pref === t.value}
          onClick={() => setPref(t.value)}
          className={clsx(
            "flex size-7 items-center justify-center rounded-md transition-colors",
            pref === t.value ? "bg-bg-muted text-fg" : "text-fg-subtle hover:text-fg",
          )}
        >
          <t.icon className="size-3.5" strokeWidth={1.75} />
        </button>
      ))}
    </div>
  );
}
