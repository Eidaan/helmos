import clsx from "clsx";

/** A ship's helm reduced to its ring and four handles, drawn in one ink. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={clsx("size-5", className)} fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" aria-hidden>
      <circle cx="12" cy="12" r="6.25" />
      <circle cx="12" cy="12" r="1.75" className="fill-accent stroke-accent" />
      <path d="M12 2.5v3.25M12 18.25v3.25M2.5 12h3.25M18.25 12h3.25" />
    </svg>
  );
}

export function Logo({ className }: { className?: string }) {
  return (
    <div className={clsx("flex items-center gap-2", className)}>
      <LogoMark />
      <span className="text-[17px] font-medium">Helmos</span>
    </div>
  );
}
