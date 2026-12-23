"use client";

import clsx from "clsx";
import {
  Banknote,
  BookOpen,
  Bot,
  Boxes,
  ChevronsUpDown,
  Factory,
  FolderKanban,
  Gauge,
  Inbox,
  Landmark,
  LayoutDashboard,
  LogOut,
  Menu,
  Monitor,
  MonitorSmartphone,
  Moon,
  ReceiptIndianRupee,
  Route,
  Search,
  ShieldCheck,
  ShoppingCart,
  SlidersHorizontal,
  Sun,
  Users,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ElementType, type ReactNode } from "react";
import { getToday, INBOX_CHANGED } from "@/lib/api";
import { keyState } from "@/lib/hooks";
import { initials } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { AuthMe } from "@/lib/types";
import { LogoMark } from "./logo";
import { CommandPalette } from "./palette";
import { useTheme, type ThemePref } from "./theme";
import { TourProvider, TourStrip, useTour } from "./tour";
import { Kbd } from "./ui";

export { INBOX_CHANGED };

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
  /** Shown only when the company uses this area. */
  module?: keyof NonNullable<AuthMe["modules"]>;
}

interface NavGroup {
  label?: string;
  items: NavItem[];
}

const NAV_GROUPS: NavGroup[] = [
  {
    items: [
      { href: "/", label: "Inbox", icon: Inbox, key: "i" },
      { href: "/today", label: "Today", icon: LayoutDashboard, key: "t" },
    ],
  },
  {
    label: "Trade",
    items: [
      { href: "/sales", label: "Sales", icon: ReceiptIndianRupee, key: "s" },
      { href: "/buy", label: "Purchases", icon: ShoppingCart, key: "y", module: "buy", anyOf: ["read:p2p.orders", "read:p2p.bills", "read:p2p.suppliers"] },
      { href: "/stock", label: "Stock", icon: Boxes, key: "k", module: "stock", anyOf: ["read:inventory.stock", "read:inventory.ledger", "read:inventory.entries"] },
      { href: "/make", label: "Production", icon: Factory, key: "m", module: "make", anyOf: ["read:mfg.work_orders", "read:mfg.boms", "read:mfg.plan"] },
      { href: "/projects", label: "Projects", icon: FolderKanban, key: "j", module: "projects", anyOf: ["read:proj.projects", "read:proj.time"] },
    ],
  },
  {
    label: "Money",
    items: [
      { href: "/books", label: "Accounts", icon: BookOpen, key: "b" },
      { href: "/banking", label: "Bank", icon: Banknote, key: "n", anyOf: ["read:conn.bank"] },
      { href: "/gst", label: "GST", icon: Landmark, key: "x", anyOf: ["read:gst.returns", "read:gst.einvoices", "read:gst.purchases"] },
      { href: "/people", label: "People", icon: Users, key: "p", module: "people", anyOf: ["read:hr.employees", "read:hr.leave", "read:pay.salaries", "read:pay.statutory"] },
    ],
  },
  {
    label: "Control",
    items: [
      { href: "/agents", label: "Agents", icon: Bot, key: "a" },
      { href: "/trust", label: "Agent limits", icon: Gauge, key: "r", anyOf: ["read:agents.list"] },
      { href: "/audit", label: "Audit trail", icon: ShieldCheck, key: "u" },
      { href: "/setup", label: "Settings", icon: SlidersHorizontal, key: "c", anyOf: ["read:settings.config"] },
    ],
  },
];

function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { me, can } = useSession();
  const groups = useMemo(
    () =>
      NAV_GROUPS.map((g) => ({
        ...g,
        items: g.items.filter((n) => (!n.anyOf || n.anyOf.some((p) => can(p))) && (!n.module || me.modules?.[n.module] !== false)),
      })).filter((g) => g.items.length),
    [can, me.modules],
  );
  const nav = useMemo(() => groups.flatMap((g) => g.items), [groups]);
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
      <TourProvider>
        {me.practice && !me.demo ? (
          <div role="note" className="border-b border-line bg-warn-soft px-4 py-2 text-center text-[13px] text-warn print:hidden">
            This is a practice server. Try anything you like, but don&apos;t enter real business data here.
          </div>
        ) : null}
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
              <button onClick={openPalette} className="flex h-8 w-full items-center gap-2 rounded-lg border border-line bg-bg px-2 text-[13px] text-fg-subtle transition-colors hover:border-line-strong">
                <Search className="size-4" strokeWidth={1.5} />
                <span className="flex-1 text-left">Search or ask</span>
                <Kbd>⌘K</Kbd>
              </button>
            </div>
            <nav className="flex-1 overflow-y-auto px-3 pt-2 pb-4">
              {groups.map((g, gi) => (
                <div key={g.label ?? gi} className={clsx(gi > 0 && "mt-5")}>
                  {g.label ? <div className="mb-1 px-2 text-[12px] text-fg-subtle">{g.label}</div> : null}
                  <div className="space-y-0.5">
                    {g.items.map((n) => {
                      const active = isActive(pathname, n.href);
                      return (
                        <Link
                          key={n.href}
                          href={n.href}
                          className={clsx(
                            "group relative flex h-8 items-center gap-2.5 rounded-md px-2 text-[14px] transition-colors",
                            active ? "bg-bg-elevated text-fg shadow-[0_0_0_1px_var(--line)]" : "text-fg-muted hover:bg-bg-hover hover:text-fg",
                          )}
                          title={`g then ${n.key}`}
                        >
                          <n.icon strokeWidth={1.5} className={clsx("size-4", active ? "text-fg" : "text-fg-subtle group-hover:text-fg-muted")} />
                          <span className="flex-1">{n.label}</span>
                          {n.href === "/" && inboxCount ? <span className="rounded-full bg-accent px-1.5 text-[11px] leading-[18px] font-medium text-accent-fg tabular-nums">{inboxCount}</span> : null}
                        </Link>
                      );
                    })}
                  </div>
                </div>
              ))}
            </nav>
            <TourLink onOpen={() => setNavOpen(false)} />
            <div className="border-t border-line px-4 py-3 text-[12px] text-fg-subtle">
              <div className="truncate">{me.company.name}</div>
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
            <TourStrip />
            <main className="min-w-0 flex-1">{children}</main>
          </div>
        </div>
        <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
      </TourProvider>
    </Ctx.Provider>
  );
}

/** Brings the guided tour back once it was put away. */
function TourLink({ onOpen }: { onOpen: () => void }) {
  const tour = useTour();
  if (!tour.available || tour.shown) return null;
  return (
    <div className="px-3 pb-3">
      <button
        onClick={() => {
          tour.start();
          onOpen();
        }}
        className="flex h-8 w-full items-center gap-2.5 rounded-md px-2 text-[14px] text-fg-muted transition-colors hover:bg-bg-hover hover:text-fg"
      >
        <Route strokeWidth={1.5} className="size-4 text-fg-subtle" />
        {tour.started ? "Carry on with the tour" : "Guided tour"}
      </button>
    </div>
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
      <button onClick={() => setOpen((o) => !o)} className="flex items-center gap-2 rounded-md py-1 pr-1.5 pl-1 hover:bg-bg-hover" aria-haspopup="menu" aria-expanded={open}>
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
                <button key={t.v} onClick={() => setPref(t.v)} className={clsx("flex h-6 items-center justify-center gap-1 rounded text-[12px]", pref === t.v ? "bg-bg font-medium text-fg shadow-sm" : "text-fg-muted hover:text-fg")}>
                  {t.icon}
                  {t.label}
                </button>
              ))}
            </div>
          </div>
          <Link role="menuitem" href="/account" onClick={() => setOpen(false)} className="flex w-full items-center gap-2 px-3.5 py-2.5 text-left text-[13px] hover:bg-bg-hover">
            <MonitorSmartphone className="size-3.5 text-fg-subtle" /> Where you&apos;re signed in
          </Link>
          <button role="menuitem" onClick={signOut} className="flex w-full items-center gap-2 px-3.5 py-2.5 text-left text-[13px] hover:bg-bg-hover">
            <LogOut className="size-3.5 text-fg-subtle" /> Sign out
          </button>
        </div>
      ) : null}
    </div>
  );
}
