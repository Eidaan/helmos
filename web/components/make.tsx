"use client";

import clsx from "clsx";
import { CheckCircle2, CircleAlert, Factory } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Fragment, useMemo } from "react";
import type { ApiError } from "@/lib/api";
import { humanize, money, qty, toNumber } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { CostNode, WipCheck, WorkOrderStatus } from "@/lib/types";
import { Badge, Button, Card, EmptyState, ErrorState, Tabs, type Tone } from "./ui";

/* ------------------------------------------------------------------ sections */

type MakeTab = "/make" | "/make/work-orders" | "/make/boms" | "/make/work-centres";
const SECTIONS: { value: MakeTab; label: string; perm: string }[] = [
  { value: "/make", label: "Overview", perm: "read:mfg.work_orders" },
  { value: "/make/work-orders", label: "Work orders", perm: "read:mfg.work_orders" },
  { value: "/make/boms", label: "Bills of materials", perm: "read:mfg.boms" },
  { value: "/make/work-centres", label: "Work centres", perm: "read:mfg.work_orders" },
];

export function useMakeSections() {
  const { can } = useSession();
  return useMemo(() => SECTIONS.filter((s) => can(s.perm)), [can]);
}

/** The tabs under the Make header; each is its own page. */
export function MakeTabs({ className }: { className?: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const sections = useMakeSections();
  const value: MakeTab = pathname.startsWith("/make/work-orders")
    ? "/make/work-orders"
    : pathname.startsWith("/make/boms")
      ? "/make/boms"
      : pathname.startsWith("/make/work-centres")
        ? "/make/work-centres"
        : "/make";
  return <Tabs variant="line" className={className} value={value} onChange={(v) => router.push(v)} tabs={sections.map(({ value: v, label }) => ({ value: v, label }))} />;
}

/* ------------------------------------------------------------------ manufacturing off */

/** Manufacturing is not switched on for the company: the API answers 409 saying so. */
export function mfgOff(e: ApiError | null | undefined): boolean {
  return !!e && (e.status === 400 || e.status === 409) && /not switched on/i.test(e.message);
}

export function MfgOff() {
  const { can } = useSession();
  const router = useRouter();
  return (
    <EmptyState
      icon={<Factory className="size-4" />}
      title="Manufacturing is off for this company"
      hint="Turn it on to keep bills of materials, raise work orders and cost what you make. It needs inventory to be on as well."
      action={
        can("read:settings.config") ? (
          <Button size="sm" onClick={() => router.push("/setup")}>
            Open Setup
          </Button>
        ) : (
          <span className="text-[13px] text-fg-subtle">Ask an admin to switch it on in Setup.</span>
        )
      }
    />
  );
}

/** An error from a manufacturing read: the calm empty state when the module is off, the usual error otherwise. */
export function MakeError({ error, onRetry, compact }: { error: ApiError; onRetry?: () => void; compact?: boolean }) {
  return mfgOff(error) ? <MfgOff /> : <ErrorState error={error} onRetry={onRetry} compact={compact} />;
}

/* ------------------------------------------------------------------ labels */

export const WO_STATUS: Record<WorkOrderStatus, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  released: { label: "Released", tone: "info" },
  in_progress: { label: "In progress", tone: "accent" },
  completed: { label: "Completed", tone: "ok" },
  closed: { label: "Closed", tone: "neutral" },
  cancelled: { label: "Cancelled", tone: "danger" },
};

export function WorkOrderStatusBadge({ status }: { status: WorkOrderStatus | string }) {
  const s = WO_STATUS[status as WorkOrderStatus] ?? { label: humanize(status), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

export function LateBadge() {
  return (
    <Badge tone="danger" title="Past its due date and not finished">
      Late
    </Badge>
  );
}

export const LOG_LABEL: Record<string, string> = {
  issue: "Materials issued",
  return: "Materials returned",
  confirm: "Operation confirmed",
  finish: "Finished goods received",
  close: "Closed",
};

/* ------------------------------------------------------------------ links */

export const workOrderHref = (id: string) => `/make/work-orders/${id}`;
export const bomHref = (code: string) => `/make/boms/${encodeURIComponent(code)}`;

export function BomLink({ code, className }: { code: string; className?: string }) {
  return (
    <Link href={bomHref(code)} onClick={(e) => e.stopPropagation()} className={clsx("font-mono text-[12px] hover:underline", className)}>
      {code}
    </Link>
  );
}

/** 4 of 10 pcs. */
export function Progress({ done, total, uom }: { done: unknown; total: unknown; uom?: string }) {
  const d = toNumber(done);
  const t = toNumber(total);
  return (
    <span className="whitespace-nowrap">
      <span className={clsx(d > 0 && d < t ? "text-fg" : d >= t ? "text-ok" : "text-fg-muted")}>{qty(done)}</span>
      <span className="font-sans text-[12px] text-fg-subtle"> of </span>
      {qty(total)}
      {uom ? <span className="ml-1 font-sans text-[12px] text-fg-subtle">{uom}</span> : null}
    </span>
  );
}

/* ------------------------------------------------------------------ WIP check */

/** A quiet line when the work-in-progress account agrees with open work orders, a warning when it doesn't. */
export function WipLine({ check }: { check: WipCheck | undefined }) {
  if (!check) return null;
  const accountLink = check.account ? (
    <Link href={`/books/accounts/${encodeURIComponent(check.account)}`} className="underline decoration-line-strong underline-offset-2 hover:decoration-accent">
      account {check.account}
    </Link>
  ) : (
    "the work in progress account"
  );
  const d = toNumber(check.difference);
  if (Number.isFinite(d) && d === 0) {
    return (
      <div className="flex items-center gap-1.5 text-[13px] text-fg-muted">
        <CheckCircle2 className="size-3.5 text-ok" />
        <span>Work orders agree with {accountLink}</span>
      </div>
    );
  }
  return (
    <Card className="border-warn/30 bg-warn-soft">
      <div className="flex items-start gap-2 px-4 py-3 text-[13px]">
        <CircleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" />
        <div>
          <div className="font-medium">
            Work in progress and {accountLink} differ by <span className="num">{money(Math.abs(d))}</span>
          </div>
          <div className="mt-0.5 text-fg-muted">
            The account shows <span className="num">{money(check.ledger)}</span> and the work orders hold <span className="num">{money(check.work_orders)}</span> of materials. A manual
            journal to the account is the usual cause.
          </div>
        </div>
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------ cost roll-up */

const SOURCE_LABEL: Record<string, string> = { stock: "Stock cost", bom: "Its own BOM", none: "No cost" };

function TreeRows({ nodes, depth }: { nodes: CostNode[]; depth: number }) {
  return (
    <>
      {nodes.map((n, i) => (
        <Fragment key={`${depth}-${i}-${n.sku}`}>
          <tr>
            <td>
              <div className="flex min-w-0 items-baseline gap-2" style={{ paddingLeft: depth * 20 }}>
                {depth ? <span className="text-fg-subtle" aria-hidden>└</span> : null}
                <span className="font-mono text-[12px] text-fg-subtle">{n.sku}</span>
                <span className={clsx("truncate", depth && "text-fg-muted")}>{n.name}</span>
              </div>
            </td>
            <td className="num text-fg-muted">{qty(n.qty)}</td>
            <td className="num text-fg-muted">{n.unit_cost !== null ? money(n.unit_cost) : "—"}</td>
            <td className="num">{n.cost !== null ? money(n.cost) : <span className="text-warn">—</span>}</td>
            <td>
              {n.source === "none" ? <Badge tone="warn">No cost</Badge> : <span className="text-[12px] text-fg-subtle">{SOURCE_LABEL[n.source] ?? humanize(n.source)}</span>}
            </td>
          </tr>
          {n.children.length ? <TreeRows nodes={n.children} depth={depth + 1} /> : null}
        </Fragment>
      ))}
    </>
  );
}

/** Components with their cost; a component made here shows its own components indented below it. */
export function CostTree({ tree }: { tree: CostNode[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="table">
        <thead>
          <tr>
            <th>Component</th>
            <th className="num">Qty per batch</th>
            <th className="num">Unit cost</th>
            <th className="num">Cost</th>
            <th>From</th>
          </tr>
        </thead>
        <tbody>
          <TreeRows nodes={tree} depth={0} />
        </tbody>
      </table>
    </div>
  );
}
