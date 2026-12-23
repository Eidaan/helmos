import type { Lookups, RefLabel } from "@/components/schema-form";
import { listCustomers, listDocs, listItems, SAVED_EVENT } from "./api";

let cached: Promise<Lookups> | null = null;

/** Customers, items and document numbers, so payloads can show names instead of ids. */
export function loadLookups(force = false): Promise<Lookups> {
  if (cached && !force) return cached;
  cached = (async () => {
    const [customers, items, quotes, orders, invoices] = await Promise.allSettled([
      listCustomers(),
      listItems(),
      listDocs("quotes"),
      listDocs("sales_orders"),
      listDocs("invoices"),
    ]);
    const refs: Record<string, RefLabel> = {};
    const add = (r: PromiseSettledResult<{ id: string; number: string; customer_name: string }[]>, kind: string, label: string) => {
      if (r.status !== "fulfilled") return;
      for (const d of r.value) refs[d.id] = { label: `${label} ${d.number}`, href: `/sales/${kind}/${d.id}` };
    };
    add(quotes, "quotes", "Quote");
    add(orders, "sales_orders", "Sales order");
    add(invoices, "invoices", "Invoice");
    const out: Lookups = { refs };
    if (customers.status === "fulfilled") {
      out.customers = customers.value;
      for (const c of customers.value) refs[c.id] = { label: c.name, href: `/sales/customers/${c.id}` };
    }
    if (items.status === "fulfilled") out.items = items.value;
    return out;
  })();
  cached.catch(() => {
    cached = null;
  });
  return cached;
}

export function invalidateLookups(): void {
  cached = null;
}

// A saved document may be one these names don't cover yet.
if (typeof window !== "undefined") window.addEventListener(SAVED_EVENT, invalidateLookups);
