import { ArrowUpRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { HeroActions, NavActions, ThemeSwitch } from "@/components/landing/actions";
import { InboxPreview } from "@/components/landing/inbox-preview";
import { LogoMark } from "@/components/logo";

export const metadata: Metadata = {
  title: { absolute: "Helmos, books and billing that prepare themselves" },
  description:
    "Accounts, GST, sales, purchases, stock and payroll for Indian small businesses. Helmos prepares the routine entries and you approve them in one inbox.",
};

const GITHUB = "https://github.com/Eidaan/helmos";

const STEPS = [
  {
    title: "It reads what comes in",
    body: "A supplier's bill, a bank statement, an order email. Helmos prepares the entry you would have typed, and shows what it checked.",
  },
  {
    title: "You approve in one place",
    body: "Each entry waits in your inbox until the right person says yes. You decide which small, routine ones can go through on their own.",
  },
  {
    title: "Nothing happens without a record",
    body: "Every entry keeps what it was based on, who approved it and when. Old records can't be quietly changed.",
  },
  {
    title: "It never moves money",
    body: "Helmos records payments you make at the bank. A supplier's bank details change only when a senior person confirms it.",
  },
];

const MODULES = [
  { name: "Accounts and GST", covers: "Ledgers, journals, month-end close, e-invoices, GSTR-1, GSTR-3B and matching your purchase credit", agents: "Books watch, GST watch" },
  { name: "Sales", covers: "Quotes, orders, deliveries, GST invoices, money received and reminders for late payers", agents: "Order intake, collections" },
  { name: "Purchases", covers: "Suppliers, purchase orders, bills checked against what arrived, TDS and MSME due dates", agents: "Bill intake, payables watch" },
  { name: "Stock", covers: "Warehouses, transfers, batches with expiry dates, stock counts and quality checks", agents: "Reorder planner, expiry watcher" },
  { name: "Production", covers: "Recipes for what you make, work orders, machine time and what each batch really cost", agents: "Production planner" },
  { name: "Payroll", covers: "Salaries, leave, PF, ESI, professional tax by state and TDS on salary", agents: "Payroll prep" },
  { name: "Projects", covers: "Timesheets, milestones, budgets, billing on time and materials or a fixed price", agents: "Project watch" },
  { name: "Bank", covers: "Upload any Indian bank statement and match it to your books. Bring your data over from Tally", agents: "Bank match" },
];

export default function WelcomePage() {
  return (
    <div className="min-h-dvh bg-bg">
      <header className="mx-auto flex h-16 w-full max-w-[1200px] items-center justify-between gap-6 px-5 md:px-8">
        <Link href="/welcome" className="flex items-center gap-2 rounded-md">
          <LogoMark />
          <span className="text-[17px] font-medium">Helmos</span>
        </Link>
        <nav className="hidden items-center gap-7 text-[14px] text-fg-muted md:flex" aria-label="Sections">
          <a href="#how" className="transition-colors hover:text-fg">
            How it works
          </a>
          <a href="#modules" className="transition-colors hover:text-fg">
            Modules
          </a>
          <a href="#open-source" className="transition-colors hover:text-fg">
            Open source
          </a>
        </nav>
        <NavActions />
      </header>

      <main>
        <section className="mx-auto grid w-full max-w-[1200px] items-center gap-12 px-5 pt-10 pb-20 md:px-8 lg:min-h-[calc(100dvh-4rem)] lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-14 lg:pt-6">
          <div className="anim-rise">
            <p className="text-[14px] text-fg-muted">For Indian small businesses</p>
            <h1 className="mt-4 text-[36px] leading-[42px] font-medium tracking-[-0.02em] text-balance md:text-[48px] md:leading-[54px]">
              Your books, billing and GST, prepared for you to approve
            </h1>
            <p className="mt-5 max-w-[48ch] text-[16px] leading-[26px] text-fg-muted">
              Helmos keeps accounts, sales, purchases, stock and payroll in one place. It drafts the routine entries, like a supplier&apos;s bill or a payment reminder, and
              you approve each one from a single inbox.
            </p>
            <div className="mt-8">
              <HeroActions />
            </div>
          </div>
          <div className="anim-rise" style={{ animationDelay: "120ms" }}>
            <InboxPreview />
          </div>
        </section>

        <section id="how" className="border-t border-line">
          <div className="mx-auto w-full max-w-[1200px] px-5 py-20 md:px-8 md:py-28">
            <div className="max-w-[56ch]">
              <h2 className="text-[28px] leading-9 font-medium tracking-[-0.01em]">How it works</h2>
              <p className="mt-3 text-[16px] leading-[26px] text-fg-muted">
                Helmos works like a careful assistant. It prepares, you decide, and the same rules apply to it as to your staff.
              </p>
            </div>
            <ol className="mt-12 grid gap-x-8 gap-y-10 sm:grid-cols-2 lg:grid-cols-4">
              {STEPS.map((s, i) => (
                <li key={s.title} className="border-t border-line-strong pt-5">
                  <div className="font-mono text-[13px] text-fg-subtle tabular-nums">{String(i + 1).padStart(2, "0")}</div>
                  <h3 className="mt-3 text-[16px] leading-6 font-medium">{s.title}</h3>
                  <p className="mt-2 text-[14px] leading-[22px] text-fg-muted">{s.body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="modules" className="border-t border-line bg-bg-subtle">
          <div className="mx-auto w-full max-w-[1200px] px-5 py-20 md:px-8 md:py-28">
            <div className="max-w-[60ch]">
              <h2 className="text-[28px] leading-9 font-medium tracking-[-0.01em]">Everything a small business keeps, in one place</h2>
              <p className="mt-3 text-[16px] leading-[26px] text-fg-muted">
                Built on public Indian rules for GST, TDS, PF, ESI and professional tax. Turn on only the parts you use.
              </p>
            </div>

            <div className="voucher relative mt-12 overflow-hidden rounded-xl border border-line">
              <div className="hidden h-11 grid-cols-[180px_minmax(0,1fr)_220px] items-center gap-6 border-b border-paper-line pr-6 pl-5 text-[12px] text-fg-subtle md:grid md:pl-8">
                <span>Module</span>
                <span>What it keeps</span>
                <span>Prepares for you</span>
              </div>
              <ul>
                {MODULES.map((m) => (
                  <li
                    key={m.name}
                    className="grid gap-1 border-b border-paper-line py-4 pr-5 pl-5 last:border-0 md:grid-cols-[180px_minmax(0,1fr)_220px] md:items-baseline md:gap-6 md:pr-6 md:pl-8"
                  >
                    <span className="text-[15px] font-medium">{m.name}</span>
                    <span className="text-[14px] leading-[22px] text-fg-muted">{m.covers}</span>
                    <span className="text-[13px] text-fg-subtle">{m.agents}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </section>

        <section id="open-source" className="border-t border-line">
          <div className="mx-auto grid w-full max-w-[1200px] items-center gap-12 px-5 py-20 md:px-8 md:py-28 lg:grid-cols-2">
            <div className="max-w-[52ch]">
              <h2 className="text-[28px] leading-9 font-medium tracking-[-0.01em]">Open source, on your own server</h2>
              <p className="mt-3 text-[16px] leading-[26px] text-fg-muted">
                Helmos is free under the Apache-2.0 licence. Run it on your own machine and your books never leave it. It works without any AI service, and can use one
                when you connect it.
              </p>
              <a href={GITHUB} rel="noreferrer" className="mt-6 inline-flex items-center gap-1 text-[15px] font-medium text-fg underline decoration-line-strong underline-offset-4 transition-colors hover:decoration-accent">
                github.com/Eidaan/helmos <ArrowUpRight className="size-4" strokeWidth={1.75} />
              </a>
            </div>
            <pre className="scroll-thin overflow-x-auto rounded-xl border border-line bg-bg-subtle p-5 font-mono text-[13px] leading-6" aria-label="Run Helmos with Docker">
              <code>
                <span className="text-fg-subtle select-none">$ </span>git clone {GITHUB}
                {"\n"}
                <span className="text-fg-subtle select-none">$ </span>cd helmos && cp .env.example .env
                {"\n"}
                <span className="text-fg-subtle select-none">$ </span>docker compose up --build
                {"\n"}
                <span className="text-fg-subtle select-none">$ </span>docker compose exec api helmos seed-demo
              </code>
            </pre>
          </div>
        </section>
      </main>

      <footer className="border-t border-line">
        <div className="mx-auto flex w-full max-w-[1200px] flex-wrap items-center justify-between gap-4 px-5 py-6 text-[13px] text-fg-subtle md:px-8">
          <div className="flex items-center gap-2">
            <LogoMark className="size-4" />
            <span>Helmos, Apache-2.0</span>
          </div>
          <div className="flex items-center gap-6">
            <a href={GITHUB} rel="noreferrer" className="transition-colors hover:text-fg">
              GitHub
            </a>
            <Link href="/login" className="transition-colors hover:text-fg">
              Sign in
            </Link>
            <ThemeSwitch />
          </div>
        </div>
      </footer>
    </div>
  );
}
