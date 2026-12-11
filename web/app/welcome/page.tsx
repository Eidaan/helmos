import { ArrowUpRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { HeroActions, NavActions, ThemeSwitch } from "@/components/landing/actions";
import { InboxPreview } from "@/components/landing/inbox-preview";
import { LogoMark } from "@/components/logo";

export const metadata: Metadata = {
  title: { absolute: "Helmos, the ERP where agents draft and people approve" },
  description:
    "Open-source ERP for Indian small businesses: GST-ready books, sales, buying, stock, manufacturing, payroll and projects. Agents draft the routine work; a person approves it in the Agent Inbox.",
};

const GITHUB = "https://github.com/Eidaan/helmos";

const STEPS = [
  {
    title: "Agents propose",
    body: "Each agent reads what comes in, like a supplier's emailed bill, a bank statement or last month's timesheets, and drafts the same command a person would run. It shows the evidence it used and how sure it is.",
  },
  {
    title: "Rules decide who approves",
    body: "An autonomy level from L0 to L4 and your approval matrix decide whether a draft runs on its own or waits in the Agent Inbox for an accountant, a finance head or an admin.",
  },
  {
    title: "Every step is on the record",
    body: "Proposals keep their evidence, the reason they were routed and who signed them off. The audit log is an append-only hash chain you can check at any time.",
  },
  {
    title: "Agents never move money",
    body: "Helmos records payments made at the bank. A payment run is a draft for a person, and a supplier's bank details change only with a finance head.",
  },
];

const MODULES = [
  { name: "Books and GST", covers: "Chart of accounts by industry, journals, month-end close, e-invoice JSON, GSTR-1 and GSTR-2B matching", agents: "Books watch, GST watch" },
  { name: "Sales", covers: "Quotes, sales orders, deliveries, GST invoices, receipts and reminders for overdue invoices", agents: "Order intake, collections" },
  { name: "Buying", covers: "Suppliers, purchase orders, bills matched three ways, TDS by section, MSME due dates", agents: "Bill intake, payables watch" },
  { name: "Stock", covers: "Warehouses, transfers, batches with expiry dates, FIFO or moving average valuation", agents: "Reorder planner, expiry watcher" },
  { name: "Manufacturing", covers: "Bills of materials, cost roll-up, work orders, work in progress and variance", agents: "Production planner" },
  { name: "Payroll", covers: "Salaries, leave, PF, ESI, professional tax by state and TDS on salary", agents: "Payroll prep" },
  { name: "Projects", covers: "Timesheets, milestones, budgets, billing on time and materials or a fixed price", agents: "Project watch" },
  { name: "Banking", covers: "Statement import from any Indian bank, matching to the books, Tally masters import", agents: "Bank reco" },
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
            <p className="text-[14px] text-fg-muted">For Indian small businesses, open source</p>
            <h1 className="mt-4 text-[36px] leading-[42px] font-medium tracking-[-0.02em] text-balance md:text-[48px] md:leading-[54px]">
              An ERP where agents draft the work and a person approves it
            </h1>
            <p className="mt-5 max-w-[48ch] text-[16px] leading-[26px] text-fg-muted">
              Helmos keeps GST-ready books, sales, buying, stock, manufacturing, payroll and projects. Agents prepare the routine entries, and each one waits in
              your Agent Inbox, with its evidence, until someone with the right role signs it off.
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
              <h2 className="text-[28px] leading-9 font-medium tracking-[-0.01em]">How work moves through Helmos</h2>
              <p className="mt-3 text-[16px] leading-[26px] text-fg-muted">
                Agents are ordinary users with permissions. They never write to the database directly; they propose commands, and the same rules that govern people
                decide what happens next.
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
              <h2 className="text-[28px] leading-9 font-medium tracking-[-0.01em]">One set of books, eight modules</h2>
              <p className="mt-3 text-[16px] leading-[26px] text-fg-muted">
                Built from public Indian rules: CGST and SGST or IGST on every invoice, e-invoice JSON, GSTR-1 and 2B, TDS, PF, ESI and professional tax. Each module has
                agents that watch it and draft what is due.
              </p>
            </div>

            <div className="voucher relative mt-12 overflow-hidden rounded-xl border border-line">
              <span aria-hidden className="absolute inset-y-0 left-6 w-[5px] border-x border-rule/70 md:left-8" />
              <div className="hidden h-11 grid-cols-[180px_minmax(0,1fr)_220px] items-center gap-6 border-b border-paper-line pr-6 pl-14 text-[12px] text-fg-subtle md:grid md:pl-16">
                <span>Module</span>
                <span>What it keeps</span>
                <span>Agents</span>
              </div>
              <ul>
                {MODULES.map((m) => (
                  <li
                    key={m.name}
                    className="grid gap-1 border-b border-paper-line py-4 pr-5 pl-12 last:border-0 md:grid-cols-[180px_minmax(0,1fr)_220px] md:items-baseline md:gap-6 md:pr-6 md:pl-16"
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
                Helmos is Apache-2.0. Run it with Docker on a machine you control, and the books stay in your own Postgres. Agents work without a language model, using
                plain matching rules, and can use any OpenAI-compatible endpoint when you point them at one.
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
