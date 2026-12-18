"use client";

import clsx from "clsx";
import { Banknote, BookOpen, Bot, Boxes, ChevronsUpDown, Factory, FolderKanban, Gauge, Inbox, Landmark, LayoutDashboard, LogOut, Menu, Monitor, Moon, ReceiptIndianRupee, Search, ShieldCheck, ShoppingCart, SlidersHorizontal, Sun, Users, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ElementType, type ReactNode } from "react";
import { getToday } from "@/lib/api";
import { keyState } from "@/lib/hooks";
import { initials } from "@/lib/format";
import { useSession } from "@/lib/session";
import { LogoMark } from "./logo";
import { CommandPalette } from "./palette";
import { useTheme, type ThemePref } from "./theme";
import { Kbd } from "./ui";

export const INBOX_CHANGED = "helmos:inbox-changed";

interface ShellCtx {
  openPalette: () => void;
}
const Ctx = createContext<ShellCtx>({ openPalette: () => {} });
export const useShell = () => useContext(Ctx);

interface NavItem {
  href: string;
  label: string;
  icon: ElementType;
  key: string;
  /** Shown only when the user holds at least one of these permissions. */
  anyOf?: string[];
}

const NAV: NavItem[] = [
  { href: "/", label: "Inbox", icon: Inbox, key: "i" },
  { href: "/today", label: "Today", icon: LayoutDashboard, key: "t" },
  { href: "/sales", label: "Sales", icon: ReceiptIndianRupee, key: "s" },
  { href: "/buy", label: "Buy", icon: ShoppingCart, key: "y", anyOf: ["read:p2p.orders", "read:p2p.bills", "read:p2p.suppliers"] },
  { href: "/books", label: "Books", icon: BookOpen, key: "b" },
  { href: "/banking", label: "Banking", icon: Banknote, key: "n", anyOf: ["read:conn.bank"] },
  { href: "/gst", label: "GST", icon: Landmark, key: "x", anyOf: ["read:gst.returns", "read:gst.einvoices", "read:gst.purchases"] },
  { href: "/stock", label: "Stock", icon: Boxes, key: "k", anyOf: ["read:inventory.stock", "read:inventory.ledger", "read:inventory.entries"] },
  { href: "/make", label: "Make", icon: Factory, key: "m", anyOf: ["read:mfg.work_orders", "read:mfg.boms", "read:mfg.plan"] },
  { href: "/projects", label: "Projects", icon: FolderKanban, key: "j", anyOf: ["read:proj.projects", "read:proj.time"] },
  { href: "/people", label: "People", icon: Users, key: "p", anyOf: ["read:hr.employees", "read:hr.leave", "read:pay.salaries", "read:pay.statutory"] },
  { href: "/agents", label: "Agents", icon: Bot, key: "a" },
  { href: "/trust", label: "Trust", icon: Gauge, key: "r", anyOf: ["read:agents.list"] },
  { href: "/setup", label: "Setup", icon: SlidersHorizontal, key: "c", anyOf: ["read:settings.config"] },
  { href: "/audit", label: "Audit", icon: ShieldCheck, key: "u" },
];

function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { me, can } = useSession();
  const nav = useMemo(() => NAV.filter((n) => !n.anyOf || n.anyOf.some((p) => can(p))), [can]);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [navOpen, setNavOpen] = useState(false);
  const [inboxCount, setInboxCount] = useState<number | null>(null);

  const refreshCount = useCallback(() => {
    getToday()
      .then((t) => setInboxCount(t.inbox_open))
      .catch(() => setInboxCount(null));
  }, []);

  useEffect(() => {
    refreshCount();
    window.addEventListener(INBOX_CHANGED, refreshCount);
    return () => window.removeEventListener(INBOX_CHANGED, refreshCount);
  }, [refreshCount]);

  useEffect(() => setNavOpen(false), [pathname]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((o) => !o);
        return;
      }
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "/") {
        e.preventDefault();
        setPaletteOpen(true);
        return;
      }
      // "g" then a letter jumps between sections.
      if (e.key === "g") {
        keyState.gAt = Date.now();
        return;
      }
      if (Date.now() - keyState.gAt < 900) {
        const item = nav.find((n) => n.key === e.key.toLowerCase());
        if (item) {
          e.preventDefault();
          keyState.gAt = 0;
          router.push(item.href);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [router, nav]);

  const openPalette = useCallback(() => setPaletteOpen(true), []);

  return (
    <Ctx.Provider value={{ openPalette }}>
      <div className="flex min-h-dvh">
        {/* Sidebar */}
        <aside
          className={clsx(
            "print:hidden fixed inset-y-0 left-0 z-40 flex w-[240px] flex-col border-r border-line bg-bg-subtle transition-transform md:sticky md:top-0 md:h-dvh md:translate-x-0",
            navOpen ? "translate-x-0" : "-translate-x-full",
          )}
        >
          <div className="flex h-14 items-center justify-between px-4">
            <Link href="/" className="flex items-center gap-2">
              <LogoMark className="size-5" />
              <span className="text-[16px] font-medium">Helmos</span>
            </Link>
            <button className="rounded p-1 text-fg-subtle hover:bg-bg-hover md:hidden" onClick={() => setNavOpen(false)} aria-label="Close menu">
              <X className="size-4" />
            </button>
          </div>
          <div className="px-3 pb-2">
            <button
              onClick={openPalette}
              className="flex h-8 w-full items-center gap-2 rounded-lg border border-line bg-bg px-2 text-[13px] text-fg-subtle transition-colors hover:border-line-strong"
            >
              <Search className="size-4" strokeWidth={1.5} />
              <span className="flex-1 text-left">Search or ask</span>
              <Kbd>⌘K</Kbd>
            </button>
          </div>
          <nav className="flex-1 space-y-0.5 px-3 pt-2 pb-4">
            {nav.map((n) => {
              const active = isActive(pathname, n.href);
              return (
                <Link
                  key={n.href}
                  href={n.href}
                  className={clsx(
                    "group relative flex h-8 items-center gap-2 rounded-lg px-2 text-[14px] transition-colors",
                    active ? "bg-bg-muted text-fg" : "text-fg-muted hover:bg-bg-hover hover:text-fg",
                  )}
                  title={`g then ${n.key}`}
                >
                  <n.icon strokeWidth={1.5} className={clsx("size-4", active ? "text-fg" : "text-fg-subtle group-hover:text-fg-muted")} />
                  <span className="flex-1">{n.label}</span>
                  {n.href === "/" && inboxCount ? (
                    <span className="font-mono text-[12px] text-accent tabular-nums">{inboxCount}</span>
                  ) : null}
                </Link>
              );
            })}
          </nav>
          <div className="border-t border-line px-4 py-4 text-[12px] text-fg-subtle">
            <div className="truncate">{me.company.name}</div>
            <div className="mt-1 font-mono">Apache-2.0</div>
          </div>
        </aside>
        {navOpen ? <div className="fixed inset-0 z-30 bg-overlay md:hidden" onClick={() => setNavOpen(false)} /> : null}

        {/* Main */}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-20 flex h-14 items-center gap-2 border-b border-line bg-bg px-3 md:px-6 print:hidden">
            <button className="rounded p-1.5 text-fg-muted hover:bg-bg-hover md:hidden" onClick={() => setNavOpen(true)} aria-label="Open menu">
              <Menu className="size-4" />
            </button>
            <button onClick={openPalette} className="flex items-center gap-2 rounded-md px-2 py-1 text-[13px] text-fg-subtle hover:bg-bg-hover md:hidden" aria-label="Search or ask">
              <Search className="size-4" />
            </button>
            <div className="flex-1" />
            <UserMenu />
          </header>
          <main className="min-w-0 flex-1">{children}</main>
        </div>
      </div>
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
    </Ctx.Provider>
  );
}

function UserMenu() {
  const { me, companies, signOut } = useSession();
  const { pref, setPref } = useTheme();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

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

  const themes: { v: ThemePref; icon: ReactNode; label: string }[] = [
    { v: "system", icon: <Monitor className="size-3.5" />, label: "System" },
    { v: "light", icon: <Sun className="size-3.5" />, label: "Light" },
    { v: "dark", icon: <Moon className="size-3.5" />, label: "Dark" },
  ];

  return (
    <div className="relative" ref={ref}>
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-2 rounded-md py-1 pr-1.5 pl-1 hover:bg-bg-hover"
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <span className="flex size-6 items-center justify-center rounded-full bg-fg text-[11px] font-medium text-bg">{initials(me.user.name)}</span>
        <span className="hidden text-left sm:block">
          <span className="block max-w-[200px] truncate text-[13px] leading-tight font-medium">{me.company.name}</span>
          <span className="block text-[12px] leading-tight text-fg-subtle">{me.roles.map((r) => r.replace(/_/g, " ")).join(", ")}</span>
        </span>
        <ChevronsUpDown className="size-3.5 text-fg-subtle" />
      </button>
      {open ? (
        <div role="menu" className="absolute right-0 mt-1.5 w-64 overflow-hidden rounded-lg border border-line bg-bg-elevated shadow-[0_8px_24px_rgba(0,0,0,0.08)] anim-pop">
          <div className="border-b border-line px-3.5 py-3">
            <div className="text-[13px] font-medium">{me.user.name}</div>
            <div className="text-[12px] text-fg-subtle">{me.company.name}</div>
            <div className="mt-1.5 flex flex-wrap gap-1">
              {me.roles.map((r) => (
                <span key={r} className="rounded bg-bg-muted px-1.5 py-0.5 text-[11px] text-fg-muted">
                  {r.replace(/_/g, " ")}
                </span>
              ))}
            </div>
            {companies.length > 1 ? <div className="mt-2 text-[12px] text-fg-subtle">Sign out to switch between your {companies.length} companies.</div> : null}
          </div>
          <div className="border-b border-line px-3.5 py-2.5">
            <div className="mb-1.5 text-[12px] text-fg-subtle">Theme</div>
            <div className="grid grid-cols-3 gap-1 rounded-md bg-bg-muted p-0.5">
              {themes.map((t) => (
                <button
                  key={t.v}
                  onClick={() => setPref(t.v)}
                  className={clsx(
                    "flex h-6 items-center justify-center gap-1 rounded text-[12px]",
                    pref === t.v ? "bg-bg font-medium text-fg shadow-sm" : "text-fg-muted hover:text-fg",
                  )}
                >
                  {t.icon}
                  {t.label}
                </button>
              ))}
            </div>
          </div>
          <button role="menuitem" onClick={signOut} className="flex w-full items-center gap-2 px-3.5 py-2.5 text-left text-[13px] hover:bg-bg-hover">
            <LogOut className="size-3.5 text-fg-subtle" /> Sign out
          </button>
        </div>
      ) : null}
    </div>
  );
}
