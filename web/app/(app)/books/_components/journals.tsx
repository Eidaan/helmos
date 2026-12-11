"use client";

import { Bot, BookOpen, Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { DateRange, SOURCE_FILTERS, SourceBadge } from "@/components/books";
import { Badge, EmptyState, ErrorState, LoadingRows, Tabs } from "@/components/ui";
import { listJournals } from "@/lib/api";
import { date, isoDay, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const LIMIT = 1000;

export function JournalsTab({ version }: { version: number }) {
  const router = useRouter();
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [source, setSource] = useState("all");
  const [query, setQuery] = useState("");
  const journals = useApi(() => listJournals({ start: start || undefined, end: end || undefined, limit: LIMIT }), [start, end, version]);

  const counts = useMemo(() => {
    const m = new Map<string, number>();
    for (const j of journals.data ?? []) m.set(j.source_type ?? "", (m.get(j.source_type ?? "") ?? 0) + 1);
    return m;
  }, [journals.data]);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (journals.data ?? []).filter(
      (j) => (source === "all" || j.source_type === source) && (!q || `${j.number} ${j.memo}`.toLowerCase().includes(q)),
    );
  }, [journals.data, source, query]);

  const filtersOn = !!(start || end);

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
        <Tabs
          value={source}
          onChange={setSource}
          tabs={SOURCE_FILTERS.map((f) => ({
            value: f.value,
            label: f.label,
            count: journals.data ? (f.value === "all" ? journals.data.length : (counts.get(f.value) ?? 0)) : undefined,
          }))}
        />
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <DateRange
            start={start}
            end={end}
            max={isoDay()}
            onChange={(s, e) => {
              setStart(s);
              setEnd(e);
            }}
          />
          <div className="relative w-full sm:w-56">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
            <input className="input pl-8" placeholder="Filter by number or memo" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
        </div>
      </div>

      {journals.loading && !journals.data ? (
        <LoadingRows rows={10} />
      ) : journals.error ? (
        <ErrorState error={journals.error} onRetry={journals.reload} />
      ) : !journals.data?.length ? (
        <EmptyState
          icon={<BookOpen className="size-4" />}
          title={filtersOn ? "No journals in these dates" : "No journals yet"}
          hint={filtersOn ? "Try a wider range." : "Invoices and receipts post here on their own. Post a manual journal for anything else, such as rent or salaries."}
        />
      ) : (
        <div className="overflow-x-auto border-t border-line">
          <table className="table">
            <thead>
              <tr>
                <th className="pl-5 md:pl-8">Number</th>
                <th>Date</th>
                <th>Memo</th>
                <th>Source</th>
                <th />
                <th className="num pr-5 md:pr-8">Amount</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((j) => (
                <tr key={j.id} className="row-link" onClick={() => router.push(`/books/journals/${j.id}`)}>
                  <td className="pl-5 font-medium whitespace-nowrap md:pl-8">
                    <span className="inline-flex items-center gap-1.5">
                      {j.number}
                      {j.created_by.startsWith("agent:") ? (
                        <span title={`Posted by the ${j.created_by.slice(6).replace(/_/g, " ")} agent`}>
                          <Bot className="size-3.5 text-fg-subtle" />
                        </span>
                      ) : null}
                    </span>
                  </td>
                  <td className="whitespace-nowrap text-fg-muted">{date(j.date)}</td>
                  <td className="max-w-[420px] truncate">{j.memo}</td>
                  <td>
                    <SourceBadge source={j.source_type} />
                  </td>
                  <td className="whitespace-nowrap">
                    {j.is_reversal ? <Badge>reversal</Badge> : null}
                    {j.reversed_by ? <Badge tone="warn">reversed by {j.reversed_by}</Badge> : null}
                  </td>
                  <td className="num pr-5 md:pr-8">{money(j.total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches these filters.</div> : null}
          {journals.data.length === LIMIT ? (
            <div className="border-t border-line px-5 py-3 text-[12px] text-fg-subtle md:px-8">Showing the latest {LIMIT.toLocaleString("en-IN")} entries. Narrow the dates to see older ones.</div>
          ) : null}
        </div>
      )}
    </>
  );
}
