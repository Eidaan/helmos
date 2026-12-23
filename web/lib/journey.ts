"use client";

import { getJourney } from "./api";
import { type ApiState, useApi, useReloadOnSave } from "./hooks";
import type { Journey } from "./types";

export type JourneyKind = "sales_orders" | "invoices";

/** The journey of one order, looked up again whenever something is saved. */
export function useJourney(kind: JourneyKind, id: string | null): ApiState<Journey> {
  const j = useApi(id ? () => getJourney(kind, id) : null, [kind, id]);
  useReloadOnSave(j.reload, !!id);
  return j;
}
