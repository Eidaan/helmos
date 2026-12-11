import clsx from "clsx";

export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" className={clsx("size-6", className)} aria-hidden>
      <rect width="64" height="64" rx="14" className="fill-fg" />
      <circle cx="32" cy="32" r="15" fill="none" stroke="var(--accent)" strokeWidth="4" />
      <path
        d="M32 11v10M32 43v10M11 32h10M43 32h10M17.2 17.2l7 7M39.8 39.8l7 7M17.2 46.8l7-7M39.8 24.2l7-7"
        className="stroke-bg"
        strokeWidth="3.5"
        strokeLinecap="round"
      />
      <circle cx="32" cy="32" r="4.5" fill="var(--accent)" />
    </svg>
  );
}

export function Logo({ className }: { className?: string }) {
  return (
    <div className={clsx("flex items-center gap-2", className)}>
      <LogoMark />
      <span className="text-[15px] font-semibold tracking-tight">Helmos</span>
    </div>
  );
}
