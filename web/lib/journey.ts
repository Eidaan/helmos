"use client";

import { useEffect } from "react";
import { getJourney, SAVED_EVENT } from "./api";
import { type ApiState, useApi } from "./hooks";
import type { Journey } from "./types";

export type JourneyKind = "sales_orders" | "invoices";

/** The journey of one order, looked up again whenever something is saved. */
export function useJourney(kind: JourneyKind, id: string | null): ApiState<Journey> {
  const j = useApi(id ? () => getJourney(kind, id) : null, [kind, id]);
  const { reload } = j;
  useEffect(() => {
    if (!id) return;
    window.addEventListener(SAVED_EVENT, reload);
    return () => window.removeEventListener(SAVED_EVENT, reload);
  }, [id, reload]);
  return j;
}
