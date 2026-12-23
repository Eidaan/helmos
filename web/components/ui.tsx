"use client";

import clsx from "clsx";
import { AlertTriangle, ArrowLeft, Inbox as InboxIcon, Loader2, RotateCw, X } from "lucide-react";
import Link from "next/link";
import { forwardRef, useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import type { ApiError } from "@/lib/api";
import type { Level } from "@/lib/types";

/* ------------------------------------------------------------------ button */

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "subtle";

export const Button = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant; size?: "sm" | "md"; loading?: boolean; kbd?: string }
>(function Button({ variant = "secondary", size = "md", loading, kbd, className, children, disabled, title, ...rest }, ref) {
  return (
    <button
      ref={ref}
      disabled={disabled || loading}
      title={title ?? (kbd ? `Shortcut: ${kbd}` : undefined)}
      className={clsx(
        "inline-flex shrink-0 select-none items-center justify-center gap-1.5 rounded-md font-medium whitespace-nowrap transition-[background-color,border-color,color,transform] duration-150 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100",
        size === "sm" ? "h-7 px-2.5 text-[13px]" : "h-9 px-3.5 text-[14px]",
        variant === "primary" && "bg-accent text-accent-fg shadow-[inset_0_1px_0_rgba(255,255,255,0.12)] hover:bg-accent-hover",
        variant === "secondary" && "border border-line-strong bg-bg text-fg hover:bg-bg-hover",
        variant === "ghost" && "text-fg-muted hover:bg-bg-hover hover:text-fg",
        variant === "subtle" && "bg-bg-muted text-fg hover:bg-bg-hover",
        variant === "danger" && "border border-line-strong bg-bg text-danger hover:bg-danger-soft",
        className,
      )}
      {...rest}
    >
      {loading ? <Loader2 className="size-3.5 animate-spin" aria-hidden /> : null}
      {children}
    </button>
  );
});

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      className={clsx(
        "inline-flex h-[18px] min-w-[18px] items-center justify-center rounded border border-line-strong bg-bg-subtle px-1 font-mono text-[11px] text-fg-subtle",
        className,
      )}
    >
      {children}
    </kbd>
  );
}

/* ------------------------------------------------------------------ badges */

export type Tone = "neutral" | "accent" | "ok" | "warn" | "danger" | "info";

export function Badge({ tone = "neutral", children, className, title }: { tone?: Tone; children: ReactNode; className?: string; title?: string }) {
  return (
    <span
      title={title}
      className={clsx(
        "inline-flex h-5 items-center gap-1 rounded-full px-2 text-[12px] font-medium whitespace-nowrap",
        tone === "neutral" && "bg-bg-muted text-fg-muted",
        tone === "accent" && "bg-accent-soft text-accent",
        tone === "ok" && "bg-ok-soft text-ok",
        tone === "warn" && "bg-warn-soft text-warn",
        tone === "danger" && "bg-danger-soft text-danger",
        tone === "info" && "bg-info-soft text-info",
        className,
      )}
    >
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, Tone> = {
  draft: "neutral",
  open: "info",
  sent: "info",
  submitted: "info",
  accepted: "neutral",
  completed: "neutral",
  paid: "ok",
  approved: "ok",
  done: "neutral",
  executed: "neutral",
  applied: "neutral",
  settled: "neutral",
  posted: "neutral",
  partly_paid: "warn",
  unpaid: "warn",
  pending_approval: "warn",
  queued: "neutral",
  expired: "neutral",
  rejected: "danger",
  cancelled: "neutral",
  dismissed: "neutral",
  failed: "danger",
  error: "danger",
  blocked: "danger",
  inbox: "warn",
  flagged: "warn",
  skipped: "neutral",
  to_confirm: "warn",
  to_send: "info",
  to_bill: "info",
  to_collect: "warn",
};

/** Plain words for stored statuses. */
const STATUS_LABEL: Record<string, string> = {
  pending_approval: "Waiting for approval",
  partly_paid: "Part paid",
  unpaid: "Unpaid",
  inbox: "Waiting",
  executed: "Done",
  to_confirm: "Your approval",
  to_send: "Goods to be sent",
  to_bill: "Invoice to be made",
  to_collect: "Payment to come",
};

export function statusLabel(status: string): string {
  const s = STATUS_LABEL[status] ?? status.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function StatusBadge({ status, overdue }: { status: string; overdue?: boolean }) {
  const tone = overdue && status !== "paid" ? "danger" : (STATUS_TONE[status] ?? "neutral");
  return (
    <span className="inline-flex items-center gap-1.5 text-[13px] whitespace-nowrap text-fg-muted">
      <span
        aria-hidden
        className={clsx(
          "size-1.5 rounded-full",
          tone === "neutral" && "bg-fg-subtle/50",
          tone === "accent" && "bg-accent",
          tone === "info" && "bg-info",
          tone === "ok" && "bg-ok",
          tone === "warn" && "bg-warn",
          tone === "danger" && "bg-danger",
        )}
      />
      <span className={clsx(tone === "danger" && "text-danger", tone === "warn" && "text-warn")}>
        {overdue && status !== "paid" ? "Overdue" : statusLabel(status)}
      </span>
    </span>
  );
}

export const LEVEL_INFO: Record<Level, { name: string; short: string; long: string }> = {
  L0: { name: "Off", short: "Off", long: "The agent does not do this. Its proposals are dropped." },
  L1: { name: "Suggest", short: "Suggests", long: "Every proposal waits in the Inbox for a person to decide." },
  L2: {
    name: "Draft",
    short: "Drafts",
    long: "It may prepare drafts on its own. Anything that commits (posts, confirms, sends) waits for a person.",
  },
  L3: {
    name: "Act with approval",
    short: "Acts inside limits",
    long: "Internal commits inside its limits run on their own. External effects (emails) and destructive actions still wait for a person.",
  },
  L4: {
    name: "Autonomous",
    short: "Autonomous",
    long: "Acts on its own inside its limits, external effects included. Destructive actions always need a person.",
  },
};

export function LevelBadge({ level, className }: { level: Level | string | null | undefined; className?: string }) {
  if (!level) return null;
  const info = LEVEL_INFO[level as Level];
  const n = Number(String(level).slice(1));
  return (
    <span
      title={info ? `${level}: ${info.name}. ${info.long}` : String(level)}
      className={clsx(
        "inline-flex h-5 items-center gap-1 rounded border px-1.5 text-[11px] font-medium tabular-nums",
        n >= 3 ? "border-accent/30 text-accent" : "border-line-strong text-fg-muted",
        className,
      )}
    >
      {level}
      {info ? <span className="font-normal text-fg-subtle">{info.name}</span> : null}
    </span>
  );
}

/* ------------------------------------------------------------------ layout bits */

export function PageHeader({
  title,
  subtitle,
  actions,
  children,
  back,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  back?: { href: string; label: string };
}) {
  return (
    <div className="border-b border-line px-5 pt-6 pb-5 md:px-8">
      {back ? (
        <Link href={back.href} className="mb-2 inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
          <ArrowLeft className="size-3.5" /> {back.label}
        </Link>
      ) : null}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="truncate text-[22px] leading-7 font-medium">{title}</h1>
          {subtitle ? <p className="mt-1 text-[14px] text-fg-muted">{subtitle}</p> : null}
        </div>
        {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
      </div>
      {children}
    </div>
  );
}

export function Card({ children, className, title, actions }: { children: ReactNode; className?: string; title?: ReactNode; actions?: ReactNode }) {
  return (
    <section className={clsx("rounded-xl border border-line bg-bg-elevated", className)}>
      {title ? (
        <header className="flex h-12 items-center justify-between gap-2 border-b border-line px-4">
          <h2 className="text-[14px] font-medium">{title}</h2>
          {actions}
        </header>
      ) : null}
      {children}
    </section>
  );
}

export function Section({ title, children, aside, className }: { title: ReactNode; children: ReactNode; aside?: ReactNode; className?: string }) {
  return (
    <section className={clsx("mt-8", className)}>
      <div className="mb-3 flex items-center justify-between gap-2">
        <h3 className="text-[13px] font-medium text-fg-muted">{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: Tone }) {
  return (
    <div className="rounded-xl border border-line bg-bg-elevated px-5 py-4">
      <div className="text-[13px] text-fg-muted">{label}</div>
      <div
        className={clsx(
          "mt-2 font-mono text-[26px] leading-8 tabular-nums",
          tone === "danger" && "text-danger",
          tone === "accent" && "text-accent",
          tone === "ok" && "text-ok",
        )}
      >
        {value}
      </div>
      {hint ? <div className="mt-1 text-[13px] text-fg-subtle">{hint}</div> : null}
    </div>
  );
}

export function KV({ rows, className }: { rows: [ReactNode, ReactNode][]; className?: string }) {
  return (
    <dl className={clsx("grid grid-cols-[minmax(110px,auto)_1fr] gap-x-6 gap-y-1.5 text-[13px]", className)}>
      {rows.map(([k, v], i) => (
        <div key={i} className="contents">
          <dt className="text-fg-subtle">{k}</dt>
          <dd className="min-w-0 break-words">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/* ------------------------------------------------------------------ states */

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={clsx("size-4 animate-spin text-fg-subtle", className)} aria-label="Loading" />;
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={clsx("skeleton", className)} aria-hidden />;
}

export function LoadingRows({ rows = 6 }: { rows?: number }) {
  return (
    <div className="space-y-2 p-4" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-7 w-full" />
      ))}
    </div>
  );
}

export function EmptyState({ title, hint, icon, action }: { title: string; hint?: ReactNode; icon?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center anim-fade">
      <div className="mb-3 flex size-9 items-center justify-center rounded-full bg-bg-muted text-fg-subtle">{icon ?? <InboxIcon className="size-4" />}</div>
      <div className="text-[14px] font-medium">{title}</div>
      {hint ? <div className="mt-1 max-w-sm text-[13px] text-fg-muted">{hint}</div> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function ErrorState({ error, onRetry, compact }: { error: ApiError | Error | null; onRetry?: () => void; compact?: boolean }) {
  if (!error) return null;
  const status = (error as ApiError).status;
  const msg = (error as ApiError).friendly ?? error.message;
  const title = status === 403 ? "You don't have permission" : status === 404 ? "Not found" : status === 0 ? "Can't reach the server" : "Something went wrong";
  return (
    <div className={clsx("flex flex-col items-center justify-center text-center anim-fade", compact ? "px-4 py-6" : "px-6 py-14")}>
      <div className="mb-3 flex size-9 items-center justify-center rounded-full bg-danger-soft text-danger">
        <AlertTriangle className="size-4" />
      </div>
      <div className="text-[14px] font-medium">{title}</div>
      <div className="mt-1 max-w-md text-[13px] text-fg-muted">{msg}</div>
      {onRetry && status !== 403 ? (
        <Button className="mt-4" size="sm" onClick={onRetry}>
          <RotateCw className="size-3.5" /> Try again
        </Button>
      ) : null}
    </div>
  );
}

export function InlineError({ children }: { children: ReactNode }) {
  if (!children) return null;
  return <div className="rounded-md border border-danger/30 bg-danger-soft px-3 py-2 text-[13px] text-danger">{children}</div>;
}

/* ------------------------------------------------------------------ tabs */

export function Tabs<T extends string>({
  value,
  onChange,
  tabs,
  className,
  variant = "pill",
}: {
  value: T;
  onChange: (v: T) => void;
  /** Tabs sharing a group show as one tab, with the members as small choices beside the row. */
  tabs: { value: T; label: ReactNode; count?: number; group?: string }[];
  className?: string;
  /** "line" is for the sections of a page and sits on the header's bottom rule; "pill" filters a list. */
  variant?: "pill" | "line";
}) {
  if (variant === "line") {
    // Collapse tabs that share a group into one top-level tab.
    const groups: { key: string; label: ReactNode; members: typeof tabs }[] = [];
    for (const t of tabs) {
      const key = t.group ?? String(t.value);
      const g = groups.find((x) => x.key === key);
      if (g) g.members.push(t);
      else groups.push({ key, label: t.group ?? t.label, members: [t] });
    }
    const active = groups.find((g) => g.members.some((m) => m.value === value));
    return (
      <div className={clsx("flex flex-col-reverse gap-2 sm:flex-row sm:items-center sm:gap-5", className)} style={{ marginBottom: -21 }}>
        <div role="tablist" className="scroll-thin flex min-w-0 gap-5 overflow-x-auto">
          {groups.map((g) => {
            const on = g === active;
            const count = g.members.length === 1 ? g.members[0].count : undefined;
            return (
              <button
                key={g.key}
                role="tab"
                aria-selected={on}
                onClick={() => !on && onChange(g.members[0].value)}
                className={clsx(
                  "inline-flex h-10 items-center gap-1.5 border-b-2 text-[14px] whitespace-nowrap transition-colors",
                  on ? "border-fg text-fg" : "border-transparent text-fg-muted hover:text-fg",
                )}
              >
                {g.label}
                {count !== undefined ? <span className="text-[12px] text-fg-subtle tabular-nums">{count}</span> : null}
              </button>
            );
          })}
        </div>
        {active && active.members.length > 1 ? (
          <div role="tablist" className="flex shrink-0 gap-0.5 self-start rounded-md bg-bg-muted p-0.5 sm:ml-auto sm:self-auto">
            {active.members.map((m) => (
              <button
                key={m.value}
                role="tab"
                aria-selected={m.value === value}
                onClick={() => onChange(m.value)}
                className={clsx(
                  "inline-flex h-7 items-center gap-1.5 rounded px-2.5 text-[13px] whitespace-nowrap transition-colors",
                  m.value === value ? "bg-bg-elevated text-fg shadow-sm" : "text-fg-muted hover:text-fg",
                )}
              >
                {m.label}
                {m.count !== undefined ? <span className="text-[12px] text-fg-subtle tabular-nums">{m.count}</span> : null}
              </button>
            ))}
          </div>
        ) : null}
      </div>
    );
  }
  return (
    <div role="tablist" className={clsx("flex gap-1 overflow-x-auto", className)}>
      {tabs.map((t) => (
        <button
          key={t.value}
          role="tab"
          aria-selected={value === t.value}
          onClick={() => onChange(t.value)}
          className={clsx(
            "inline-flex h-7 items-center gap-1.5 rounded-full border px-3 text-[13px] whitespace-nowrap transition-colors",
            value === t.value ? "border-fg/80 bg-fg text-bg" : "border-line text-fg-muted hover:border-line-strong hover:text-fg",
          )}
        >
          {t.label}
          {t.count !== undefined ? <span className={clsx("text-[12px] tabular-nums", value === t.value ? "text-bg/70" : "text-fg-subtle")}>{t.count}</span> : null}
        </button>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ sheet (side panel) */

export function Sheet({
  open,
  onClose,
  title,
  children,
  footer,
  width = "max-w-xl",
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  width?: string;
}) {
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey, true);
    const t = window.setTimeout(() => {
      const first = panel.current?.querySelector<HTMLElement>("input, select, textarea, button[data-autofocus]");
      first?.focus();
    }, 30);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.clearTimeout(t);
      prev?.focus?.();
    };
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-overlay anim-fade" onClick={onClose} />
      <div ref={panel} className={clsx("relative flex h-full w-full flex-col border-l border-line bg-bg anim-slide", width)}>
        <header className="flex items-center justify-between border-b border-line px-5 py-3">
          <h2 className="text-[14px] font-medium">{title}</h2>
          <button onClick={onClose} className="rounded p-1 text-fg-subtle hover:bg-bg-hover hover:text-fg" aria-label="Close">
            <X className="size-4" />
          </button>
        </header>
        <div className="scroll-thin flex-1 overflow-y-auto px-5 py-4">{children}</div>
        {footer ? <footer className="flex items-center justify-end gap-2 border-t border-line px-5 py-3">{footer}</footer> : null}
      </div>
    </div>
  );
}

export function Field({ label, error, hint, children, required }: { label: ReactNode; error?: string; hint?: ReactNode; children: ReactNode; required?: boolean }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[13px] font-medium text-fg-muted">
        {label}
        {required ? <span className="text-accent"> *</span> : null}
      </span>
      {children}
      {error ? <span className="mt-1 block text-[12px] text-danger">{error}</span> : hint ? <span className="mt-1 block text-[12px] text-fg-subtle">{hint}</span> : null}
    </label>
  );
}

export function TextLink({ href, children, className }: { href: string; children: ReactNode; className?: string }) {
  return (
    <Link href={href} className={clsx("text-fg underline decoration-line-strong underline-offset-2 hover:decoration-accent", className)}>
      {children}
    </Link>
  );
}

export function ScoreBar({ value, className }: { value: number; className?: string }) {
  const v = Math.max(0, Math.min(1, value));
  return (
    <span className={clsx("inline-flex items-center gap-1.5", className)}>
      <span className="relative h-1.5 w-12 overflow-hidden rounded-full bg-bg-muted">
        <span
          className={clsx("absolute inset-y-0 left-0 rounded-full", v >= 0.9 ? "bg-ok" : v >= 0.6 ? "bg-warn" : "bg-danger")}
          style={{ width: `${v * 100}%` }}
        />
      </span>
      <span className="text-[12px] text-fg-muted tabular-nums">{Math.round(v * 100)}%</span>
    </span>
  );
}

export function UsageBar({ ratio, wide }: { ratio: number; wide?: boolean }) {
  const r = Math.max(0, ratio);
  return (
    <span className="inline-flex items-center gap-2">
      <span className={clsx("relative h-1.5 overflow-hidden rounded-full bg-bg-muted", wide ? "w-40" : "w-20")}>
        <span className={clsx("absolute inset-y-0 left-0 rounded-full", r > 1 ? "bg-danger" : r > 0.75 ? "bg-warn" : "bg-fg-subtle")} style={{ width: `${Math.min(1, r) * 100}%` }} />
      </span>
      <span className="text-[12px] text-fg-muted tabular-nums">{Math.round(r * 100)}%</span>
    </span>
  );
}
