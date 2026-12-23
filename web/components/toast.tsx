"use client";

import clsx from "clsx";
import { CheckCircle2, CircleAlert, Info, X } from "lucide-react";
import Link from "next/link";
import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";

type ToastTone = "ok" | "error" | "info";
interface Toast {
  id: number;
  tone: ToastTone;
  title: string;
  body?: string;
  href?: string;
  hrefLabel?: string;
}

interface ToastApi {
  show: (t: Omit<Toast, "id">) => void;
  ok: (title: string, body?: string) => void;
  error: (title: string, body?: string) => void;
  info: (title: string, body?: string) => void;
}

const Ctx = createContext<ToastApi | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const seq = useRef(0);

  const dismiss = useCallback((id: number) => setToasts((ts) => ts.filter((t) => t.id !== id)), []);
  const show = useCallback(
    (t: Omit<Toast, "id">) => {
      const id = ++seq.current;
      setToasts((ts) => [...ts.slice(-3), { ...t, id }]);
      window.setTimeout(() => dismiss(id), t.tone === "error" ? 7000 : 4500);
    },
    [dismiss],
  );

  const api = useMemo<ToastApi>(
    () => ({
      show,
      ok: (title, body) => show({ tone: "ok", title, body }),
      error: (title, body) => show({ tone: "error", title, body }),
      info: (title, body) => show({ tone: "info", title, body }),
    }),
    [show],
  );

  return (
    <Ctx.Provider value={api}>
      {children}
      {/* Above the bar of buttons at the bottom of the Inbox and of every form, never over it. */}
      <div className="pointer-events-none fixed right-4 bottom-20 z-[60] flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className="pointer-events-auto flex items-start gap-2.5 rounded-lg border border-line bg-bg-elevated px-3.5 py-3 shadow-lg shadow-black/5 anim-pop">
            {t.tone === "ok" ? (
              <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-ok" />
            ) : t.tone === "error" ? (
              <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" />
            ) : (
              <Info className="mt-0.5 size-4 shrink-0 text-info" />
            )}
            <div className="min-w-0 flex-1">
              <div className={clsx("text-[13px] font-medium", t.tone === "error" && "text-danger")}>{t.title}</div>
              {t.body ? <div className="mt-0.5 text-[13px] text-fg-muted">{t.body}</div> : null}
              {t.href ? (
                <Link href={t.href} className="mt-1 inline-block text-[13px] font-medium text-accent hover:underline">
                  {t.hrefLabel ?? "Open"}
                </Link>
              ) : null}
            </div>
            <button onClick={() => dismiss(t.id)} className="text-fg-subtle hover:text-fg" aria-label="Dismiss">
              <X className="size-3.5" />
            </button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useToast(): ToastApi {
  const c = useContext(Ctx);
  if (!c) throw new Error("useToast outside ToastProvider");
  return c;
}
