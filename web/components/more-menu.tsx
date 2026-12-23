"use client";

import { ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button } from "./ui";

export interface MoreItem {
  label: string;
  hint?: string;
  onClick: () => void;
}

/** The less common actions of a page, kept off its header so the next step stands out. */
export function MoreMenu({ items, label = "More" }: { items: (MoreItem | null)[]; label?: string }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const shown = items.filter((i): i is MoreItem => i !== null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (!shown.length) return null;
  return (
    <div className="relative" ref={ref}>
      <Button onClick={() => setOpen((o) => !o)} aria-haspopup="menu" aria-expanded={open}>
        {label} <ChevronDown className="size-3.5" />
      </Button>
      {open ? (
        <div role="menu" className="absolute top-full right-0 z-10 mt-1.5 w-[min(300px,calc(100vw-2.5rem))] rounded-lg border border-line bg-bg-elevated p-1 shadow-[0_8px_24px_rgba(0,0,0,0.08)] anim-pop max-sm:right-auto max-sm:left-0">
          {shown.map((i) => (
            <button
              key={i.label}
              role="menuitem"
              className="block w-full rounded-md px-3 py-2 text-left hover:bg-bg-hover"
              onClick={() => {
                setOpen(false);
                i.onClick();
              }}
            >
              <span className="block text-[14px]">{i.label}</span>
              {i.hint ? <span className="block text-[12px] text-fg-subtle">{i.hint}</span> : null}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
